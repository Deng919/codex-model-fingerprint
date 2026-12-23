"""Regression checks for updating and pinning model fingerprint references."""

from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import zstandard

from plugins.current_chat_fingerprint.runtime import fingerprint, live_reference


class LiveReferenceTest(unittest.TestCase):
    def test_cache_refresh_reuse_and_fallback(self):
        real = fingerprint.bundled_reference()
        older = replace(real, detector=SimpleNamespace(built_at="2026-11-19T00:00:00Z"), sha256="0" * 64)
        raw_manifest = (fingerprint.REFERENCE / "unified_bank.json").read_bytes()
        manifest = live_reference._manifest(raw_manifest)
        raw_detector = (fingerprint.REFERENCE / "shared_detector.bin").read_bytes()
        compressed = zstandard.ZstdCompressor(level=1).compress(raw_detector)
        parts = (compressed[: len(compressed) // 2], compressed[len(compressed) // 2 :])
        downloads = {"bundle.json": raw_manifest, **{
            "chunks/" + name: part for name, part in zip(manifest.parts, parts, strict=True)
        }}
        requests = []

        def fake_download(_client, name, _limit, _deadline):
            requests.append(name)
            return downloads[name]

        directory = live_reference.cache_directory().parent
        directory.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="test-reference-", dir=directory) as temp:
            storage = Path(temp)
            with patch.object(live_reference, "cache_directory", return_value=storage), \
                 patch.object(live_reference, "bundled_reference", return_value=older), \
                 patch.object(live_reference, "_download", side_effect=fake_download):
                first = live_reference.select_reference()
                self.assertEqual(first.update, "updated")
                self.assertEqual(first.sha256, real.sha256)
                self.assertEqual(len(requests), 1 + len(manifest.parts))

                requests.clear()
                again = live_reference.select_reference()
                self.assertEqual(again.update, "current")
                self.assertEqual(again.sha256, first.sha256)
                self.assertEqual(requests, ["bundle.json"])

                invalid = json.loads(raw_manifest)
                invalid["files"][live_reference.DETECTOR]["sha256"] = "1" * 64
                downloads["bundle.json"] = json.dumps(invalid).encode()
                rejected = live_reference.select_reference()
                self.assertEqual(rejected.update, "fallback")
                self.assertEqual(rejected.sha256, first.sha256)
                self.assertEqual([file.name for file in storage.glob("*.bin")], [manifest.filename])

                with patch.object(live_reference, "_download", side_effect=TimeoutError):
                    offline = live_reference.select_reference()
                self.assertEqual(offline.update, "fallback")
                self.assertEqual(offline.sha256, first.sha256)

    def test_concurrent_runs_keep_their_original_reference(self):
        first = fingerprint.bundled_reference()
        second = replace(first, sha256="1" * 64, update="updated")
        snapshots = iter((first, second))
        tool = fingerprint.CurrentChatDetector(lambda: next(snapshots)).detect_current_chat_model
        run_a = tool()
        run_b = tool()
        self.assertEqual(run_a["reference_sha256"], first.sha256)
        self.assertEqual(run_b["reference_sha256"], second.sha256)
        for reply in ("12", "23", "34"):
            run_a = tool(run_a["run_id"], run_a["probe_id"], reply)
            self.assertEqual(run_a["reference_sha256"], first.sha256)
        self.assertEqual(run_a["status"], "completed")
        self.assertEqual(run_a["used_replies"], 0)


if __name__ == "__main__":
    unittest.main()
