"""Launch the plugin's isolated Python runtime over standard input and output."""

import os
from pathlib import Path
import subprocess
import sys
import venv


ROOT = Path(__file__).resolve().parent


def runtime_dir() -> Path:
    if os.name == "nt":
        dev = Path("D:/Dev")
        if dev.is_dir():
            return dev / "current-chat-fingerprint-runtime"
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "CurrentChatFingerprint" / "runtime"
    data = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return data / "current-chat-fingerprint" / "runtime"


def main() -> int:
    directory = runtime_dir()
    executable = directory / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if sys.argv[1:] == ["--prepare"]:
        if not executable.is_file():
            venv.EnvBuilder(with_pip=True).create(directory)
        subprocess.run(
            [str(executable), "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")],
            check=True,
        )
        subprocess.run([str(executable), "-m", "pip", "check"], check=True)
        return 0
    if not executable.is_file():
        print("Fingerprint runtime missing. Run: python launch.py --prepare", file=sys.stderr)
        return 1
    return subprocess.run([str(executable), "-X", "utf8", str(ROOT / "mcp_server.py")]).returncode


if __name__ == "__main__":
    raise SystemExit(main())
