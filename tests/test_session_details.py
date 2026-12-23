"""Check account redaction and exact-thread lookup without using real account details."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from plugins.current_chat_fingerprint.runtime import fingerprint, session_details

THREAD = "11223344-5566-7788-99aa-bbccddeeff00"
OTHER = "11223344-5566-7788-99aa-bbccddeeff01"


class SessionDetailsTests(unittest.TestCase):
    def test_masks_without_echoing_unusable_values(self):
        self.assertEqual(session_details.mask_email("alice@example.com"), "al***ce@example.com")
        self.assertEqual(session_details.mask_email("xy@example.com"), "x***@example.com")
        self.assertIsNone(session_details.mask_email("sk-not-an-email"))

    def test_api_route_reads_only_exact_thread(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with closing(sqlite3.connect(home / "state_1.sqlite")) as db:
                db.execute("CREATE TABLE threads (id, model, model_provider)")
                db.executemany("INSERT INTO threads VALUES (?,?,?)", [
                    (THREAD, "gpt-6.2-sol", "api-gateway"),
                    (OTHER, "gpt-6.3-astra", "openai"),
                ])
                db.commit()
            (home / "config.toml").write_text(
                '[model_providers.api-gateway]\nrequires_openai_auth = false\n'
                'experimental_bearer_token = "fixture-never-returned"\n', encoding="utf-8"
            )
            with patch.dict(os.environ, {"CODEX_HOME": tmp, "CODEX_THREAD_ID": THREAD}), \
                 patch.object(session_details, "_active_host_account") as account:
                actual = session_details.session_details(THREAD)
                wrong = session_details.session_details(OTHER)
            self.assertEqual(actual, {
                "login_method": "api", "masked_account": None,
                "provider": "api-gateway", "requested_model": "gpt-6.2-sol",
            })
            self.assertIsNone(wrong["requested_model"])
            account.assert_not_called()

    def test_confirmed_host_login_returns_only_masked_email(self):
        with patch.dict(os.environ, {"CODEX_THREAD_ID": THREAD}), \
             patch.object(session_details, "_thread", return_value=("gpt-6.3-astra", "openai")), \
             patch.object(session_details, "_active_host_account", return_value={"type": "chatgpt", "email": "alice@example.com"}):
            result = session_details.session_details(THREAD)
        self.assertEqual(result["login_method"], "chatgpt")
        self.assertEqual(result["masked_account"], "al***ce@example.com")
        self.assertNotIn("alice@example.com", repr(result))

    def test_result_keeps_initial_meta_and_offers_no_account_when_unavailable(self):
        selected = dict(login_method="unknown", masked_account=None, provider=None, requested_model=None)
        detector = fingerprint.CurrentChatDetector(session_details=lambda _: selected)
        call = detector.detect_current_chat_model
        state = call(thread_id=THREAD)
        for text in ("12", "31", "43"):
            state = call(state["run_id"], state["probe_id"], text)
        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["session"], selected)


if __name__ == "__main__":
    unittest.main()
