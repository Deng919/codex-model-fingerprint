"""Refresh the public lm-detector reference at the start of a probe."""

from dataclasses import dataclass, replace
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import sys
import tempfile
import time

import httpx
import zstandard

from .fingerprint import Reference, bundled_reference
from .vendor import lmfpd
from .vendor.lmfpd._codec import decode_detector
from .vendor.lmfpd._data import _reference_data

SOURCE = "https://lm.ikale.io/data/"
DETECTOR = "shared_detector.bin"
MANIFEST_LIMIT = 256 * 1024
COMPRESSED_LIMIT = 48 * 1024 * 1024
DETECTOR_LIMIT = 96 * 1024 * 1024
UPDATE_BUDGET = 12
PART_NAME = re.compile(r"shared_detector\.bin\.[a-f0-9]{16}\.[0-9]{1,3}\.zst")
CACHE_NAME = re.compile(r"[0-9]{8}T[0-9]{12}Z-[a-f0-9]{64}\.bin")


@dataclass(frozen=True)
class Manifest:
    raw: bytes
    data: dict
    built: datetime
    digest: str
    parts: tuple[str, ...]

    @property
    def filename(self) -> str:
        return f"{self.built:%Y%m%dT%H%M%S%fZ}-{self.digest}.bin"


def cache_directory() -> Path:
    if os.name == "nt" and Path("D:/Cache").is_dir():
        return Path("D:/Cache/current-chat-fingerprint/reference")
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / "current-chat-fingerprint" / "reference"


def _manifest(raw: bytes) -> Manifest:
    if not 0 < len(raw) <= MANIFEST_LIMIT:
        raise ValueError("Invalid reference manifest size")
    data = json.loads(raw)
    file = data["files"][DETECTOR]
    built = datetime.fromisoformat(data["built_at"])
    parts = file["parts"]
    digest = file["sha256"]
    if (
        data["schema"] != "lmfpd-data-v1"
        or data["detector_schema"] != "shared-detector-v2"
        or not data["models"]
        or built.tzinfo is None
        or not re.fullmatch(r"[a-f0-9]{64}", digest)
        or not isinstance(parts, list)
        or not 1 <= len(parts) <= 16
        or len(set(parts)) != len(parts)
        or not all(PART_NAME.fullmatch(part) for part in parts)
    ):
        raise ValueError("Unsupported reference manifest")
    return Manifest(raw, data, built.astimezone(UTC), digest, tuple(parts))


def _load_snapshot(manifest: Manifest, data: bytes) -> Reference:
    if not 0 < len(data) <= DETECTOR_LIMIT or hashlib.sha256(data).hexdigest() != manifest.digest:
        raise ValueError("The detector does not match the published SHA-256")
    try:
        return Reference(lmfpd.Detector(*_reference_data(manifest.data, decode_detector(data))), manifest.digest)
    except Exception as error:
        raise ValueError("Incompatible reference detector") from error


def _cache_files(directory: Path) -> list[Path]:
    try:
        return sorted((p for p in directory.iterdir() if CACHE_NAME.fullmatch(p.name)), reverse=True)
    except OSError:
        return []


def _read_cache(directory: Path, fallback: Reference) -> Reference:
    minimum_date = datetime.fromisoformat(fallback.detector.built_at)
    for candidate in _cache_files(directory):
        try:
            with candidate.open("rb") as reader:
                (length,) = struct.unpack("<I", reader.read(4))
                if not 0 < length <= MANIFEST_LIMIT:
                    continue
                manifest = _manifest(reader.read(length))
                if manifest.filename != candidate.name or manifest.built < minimum_date:
                    continue
                return _load_snapshot(manifest, reader.read(DETECTOR_LIMIT + 1))
        except (OSError, ValueError, KeyError, TypeError, struct.error):
            continue
    return fallback


def _save_cache(directory: Path, manifest: Manifest, detector: bytes) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=directory, prefix=".staging-", delete=False) as temporary:
        staging = Path(temporary.name)
        try:
            temporary.write(struct.pack("<I", len(manifest.raw)))
            temporary.write(manifest.raw)
            temporary.write(detector)
            temporary.close()
            os.replace(staging, directory / manifest.filename)
        finally:
            temporary.close()
            staging.unlink(missing_ok=True)

    for old in _cache_files(directory)[2:]:
        try:
            old.unlink()
        except OSError:
            pass


def _download(client: httpx.Client, name: str, limit: int, deadline: float) -> bytes:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Reference update deadline exceeded")
    output = bytearray()
    with client.stream("GET", SOURCE + name, timeout=min(remaining, 5)) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes(chunk_size=64 * 1024):
            if time.monotonic() > deadline:
                raise TimeoutError("Reference update deadline exceeded")
            if len(output) + len(chunk) > limit:
                raise ValueError("Reference download exceeded size limit")
            output.extend(chunk)
    return bytes(output)


def select_reference() -> Reference:
    """Check upstream once per run. Only a compatible, verified bundle may replace the cache."""
    directory = cache_directory()
    current = _read_cache(directory, bundled_reference())
    deadline = time.monotonic() + UPDATE_BUDGET
    try:
        with httpx.Client() as client:
            manifest = _manifest(_download(client, "bundle.json", MANIFEST_LIMIT, deadline))
            if manifest.built < datetime.fromisoformat(current.detector.built_at):
                return replace(current, update="fallback", note="上游返回了较早版本，已使用本机较新的有效参考库。")
            if manifest.digest == current.sha256:
                return replace(current, update="current")

            compressed = bytearray()
            for part in manifest.parts:
                compressed.extend(
                    _download(client, "chunks/" + part, COMPRESSED_LIMIT - len(compressed), deadline)
                )

        decompressor = zstandard.ZstdDecompressor(max_window_size=DETECTOR_LIMIT)
        with decompressor.stream_reader(compressed, read_across_frames=True) as reader:
            raw_detector = reader.read(DETECTOR_LIMIT + 1)
        refreshed = _load_snapshot(manifest, raw_detector)
    except (OSError, ValueError, KeyError, TypeError, httpx.HTTPError, zstandard.ZstdError):
        return replace(current, update="fallback", note="本次未能验证上游更新，已使用本机有效的参考库。")

    try:
        _save_cache(directory, manifest, raw_detector)
    except OSError:
        return replace(refreshed, update="updated", note="本次使用更新后的库，写入本机缓存失败。")
    return replace(refreshed, update="updated")
