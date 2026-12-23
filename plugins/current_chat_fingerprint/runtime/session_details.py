"""Read and minimize metadata for the exact Codex conversation being sampled."""

from contextlib import closing
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import sqlite3
import subprocess
from threading import Thread
from time import monotonic
import tomllib
from uuid import UUID

IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}")


def _identifier(value: object) -> str | None:
    return value if isinstance(value, str) and IDENTIFIER.fullmatch(value) else None


def mask_email(email: object) -> str | None:
    if not isinstance(email, str) or not re.fullmatch(r"[^@\s]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", email):
        return None
    local, domain = email.rsplit("@", 1)
    if len(local) <= 4:
        return f"{local[:1]}***@{domain}"
    return f"{local[:2]}***{local[-2:]}@{domain}"


def _thread(home: Path, thread_id: str) -> tuple[str | None, str | None]:
    for path in sorted(home.glob("state_*.sqlite"), reverse=True):
        if not path.is_file():
            continue
        try:
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.4)) as db:
                row = db.execute(
                    "SELECT model, model_provider FROM threads WHERE id = ?", (thread_id,)
                ).fetchone()
        except sqlite3.Error:
            continue
        if row:
            return _identifier(row[0]), _identifier(row[1])
    return None, None


def _uses_custom_api(home: Path, provider: str) -> bool:
    try:
        with (home / "config.toml").open("rb") as config:
            entry = tomllib.load(config).get("model_providers", {}).get(provider, {})
        return bool(entry.get("env_key")) or entry.get("requires_openai_auth") is False
    except (OSError, ValueError, AttributeError, TypeError):
        return False


def _active_host_account(home: Path, thread_id: str) -> dict:
    """Use the running Codex host's public account API after checking its active thread."""
    socket = home / "app-server-control" / "app-server-control.sock"
    if not socket.exists():
        return {}
    deadline = monotonic() + 3
    messages: Queue = Queue()
    try:
        process = subprocess.Popen(
            ["codex", "app-server", "proxy", "--sock", str(socket)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        return {}

    def receive():
        for line in process.stdout:
            try:
                messages.put(json.loads(line))
            except ValueError:
                continue
        messages.put(None)

    def send(method, params=None, number=None):
        request = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            request["params"] = params
        if number is not None:
            request["id"] = number
        process.stdin.write(json.dumps(request) + "\n")
        process.stdin.flush()

    def result(number):
        while (remaining := deadline - monotonic()) > 0:
            message = messages.get(timeout=remaining)
            if message is None:
                break
            if isinstance(message, dict) and message.get("id") == number:
                return message.get("result") or {}
        return {}

    receiver = Thread(target=receive, daemon=True)
    receiver.start()
    try:
        send("initialize", {"clientInfo": {"name": "model-fingerprint", "version": "0.3.0"}}, 1)
        if not result(1):
            return {}
        send("initialized")
        send("thread/read", {"threadId": thread_id, "includeTurns": False}, 2)
        thread = result(2).get("thread") or {}
        if (
            thread.get("id") != thread_id
            or thread.get("modelProvider") != "openai"
            or (thread.get("status") or {}).get("type") != "active"
        ):
            return {}
        send("account/read", {"refreshToken": False}, 3)
        account = result(3).get("account")
        return account if isinstance(account, dict) else {}
    except (Empty, OSError, AttributeError):
        return {}
    finally:
        try:
            process.stdin.close()
        except OSError:
            pass
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        receiver.join(timeout=0.5)
        process.stdout.close()


def session_details(thread_id: str | None) -> dict[str, str | None]:
    details: dict[str, str | None] = {
        "login_method": "unknown",
        "masked_account": None,
        "provider": None,
        "requested_model": None,
    }
    host_thread = os.environ.get("CODEX_THREAD_ID")
    if host_thread and thread_id and host_thread.lower() != thread_id.lower():
        return details
    try:
        exact_thread = str(UUID(host_thread or thread_id or ""))
    except ValueError:
        return details

    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    model, provider = _thread(home, exact_thread)
    details.update(provider=provider, requested_model=model)
    if provider == "openai":
        account = _active_host_account(home, exact_thread)
        if account.get("type") == "chatgpt":
            details.update(login_method="chatgpt", masked_account=mask_email(account.get("email")))
        elif account.get("type") == "apiKey":
            details["login_method"] = "api"
    elif provider and _uses_custom_api(home, provider):
        details["login_method"] = "api"
    return details
