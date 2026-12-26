"""Exercise orchestration and fail-closed routing without consuming account quota."""

import random
from threading import Event
import unittest
from unittest.mock import patch

import cockpit_runner as runner
from fingerprint_panel import confidence_text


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


    def test_one_probe_remains_visible_when_the_next_round_cannot_start(self):
        calls = []
        reports = []
        randomizer = random.Random(71)

        def artifact(_batch, _item, expected):
            numbers = [
                randomizer.randint(1, 175) if index % 2 == 0 else randomizer.randint(181, 355)
                for index in range(expected)
            ]
            return runner.ProbeReply(text=", ".join(map(str, numbers)), expected_count=expected)

        class OneRound:
            def sample(_self, _selected, _model, _prompt):
                calls.append(1)
                if len(calls) > 1:
                    raise runner.CockpitError("未能打开下一轮。")
                return "batch", "completed", {
                    "items": [{"status": "completed", "accountId": "first", "id": "first"}]
                }

        with patch.object(runner, "Desktop", OneRound), patch.object(runner, "_artifact", artifact):
            runner.run_detection(
                [self.first], "gpt-6.3-astra", Event(), lambda note, rows: reports.append((note, rows))
            )

        self.assertEqual(len(calls), 2)
        status, outcomes = reports[-1]
        self.assertIn("已保留已收集样本", status)
        row = outcomes[self.first.id]
        self.assertEqual(row.successful, 1)
        self.assertTrue(row.candidate)
        self.assertEqual(row.status, "仅候选排名")
        self.assertIsNone(row.confidence)
        self.assertEqual(confidence_text(row), "仅排名")
        self.assertIn("1/3", row.detail)

    def test_confidence_labels_keep_ranking_distinct_from_calibration(self):
        self.assertEqual(confidence_text(runner.ResultRow(3, "已评分", "GPT", 0.98)), "98.00%")
        self.assertEqual(confidence_text(runner.ResultRow(3, "仅候选排名", "GPT")), "未校准")
        self.assertEqual(confidence_text(runner.ResultRow(0, "模型不支持")), "未评分")
        self.assertEqual(confidence_text(runner.ResultRow(0, "正在检测 1/3")), "采样中")

    def test_current_cockpit_model_field_alias_is_supported(self):
        self.assertIn("模型 模型", runner.MODEL)

if __name__ == "__main__":
    unittest.main()
