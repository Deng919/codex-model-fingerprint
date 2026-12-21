"""Exercise orchestration and fail-closed routing without consuming account quota."""

import random
from threading import Event
import unittest
from unittest.mock import patch

import cockpit_runner as runner


class DetectionTest(unittest.TestCase):
    def setUp(self):
        self.first = runner.Account("first", "first@example.test", "plus")
        self.second = runner.Account("second", "second@example.test", "free")

    def test_three_probes_and_model_rejection(self):
        calls = []
        reports = []
        model = "gpt-6.3-astra"
        rng = random.Random(12)

        def artifact(_batch, _item, expected):
            digits = [
                rng.randint(1, 175) if i % 2 == 0 else rng.randint(181, 355)
                for i in range(expected)
            ]
            return runner.ProbeReply(text=", ".join(map(str, digits)), expected_count=expected)

        class FakeDesktop:
            def sample(_self, selected, requested, prompt):
                self.assertEqual(requested, model)
                self.assertTrue(prompt)
                calls.append([account.id for account in selected])
                items = [{"status": "completed", "accountId": "first", "id": "first"}]
                if len(selected) == 2:
                    items.append({"status": "failed", "accountId": "second", "error": "model is not supported"})
                return "batch", "completed", {"items": items}

        with patch.object(runner, "Desktop", FakeDesktop), patch.object(runner, "_artifact", artifact):
            runner.run_detection(
                [self.first, self.second], model, Event(), lambda status, outcomes: reports.append((status, outcomes))
            )

        self.assertEqual(calls, [["first", "second"], ["first"], ["first"]])
        status, outcomes = reports[-1]
        self.assertEqual(status, "检测完成")
        self.assertEqual(outcomes["first"].successful, 3)
        self.assertTrue(outcomes["first"].candidate)
        self.assertIsNotNone(outcomes["first"].confidence)
        self.assertEqual(outcomes["second"].status, "模型不支持")

    def test_rejects_wrong_actual_model_and_accounts(self):
        requested = "gpt-6.3-astra"
        with self.assertRaisesRegex(runner.CockpitError, "请求模型"):
            runner._verify_batch(("id", "running", {"model": "gpt-6-astra"}), requested, [self.first])
        with self.assertRaisesRegex(runner.CockpitError, "勾选名单"):
            runner._verify_batch(
                ("id", "running", {"model": requested, "items": [{"accountId": self.second.id}]}),
                requested,
                [self.first],
            )


if __name__ == "__main__":
    unittest.main()
