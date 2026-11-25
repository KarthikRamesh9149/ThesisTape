"""Exercises the actual test-budget guard and real receipt lifecycle without a paid provider."""

import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from evaluations.financegym_v2 import test_spend
from evaluations.financegym_v2.evaluator import (
    web_holdout_grade as grade,
)
from evaluations.financegym_v2.evaluator import (
    web_holdout_study as study,
)
from scripts.sol_baseline import json_bytes
from scripts.sol_provider import Result


class InvalidPlan:
    def __init__(self):
        self.calls = 0

    def count(self, prompt):
        return 100

    def generate(self, payload):
        self.calls += 1
        return Result(
            {
                "id": f"mock-{self.calls}",
                "status": "completed",
                "model": payload["model"],
                "service_tier": "default",
                "usage": {
                    "input_tokens": 100,
                    "output_tokens": 2,
                    "total_tokens": 102,
                    "input_tokens_details": {"cached_tokens": 0},
                },
                "output": [
                    {
                        "role": "assistant",
                        "type": "message",
                        "content": [{"type": "output_text", "text": "{}"}],
                    }
                ],
            },
            f"fixture-{self.calls}",
            0,
        )


class WebHoldoutTests(unittest.TestCase):
    def test_full_reservation_guard_data_separation_stop_rule_and_free_replay(self):
        provider = InvalidPlan()
        get = study.locked

        def agent_only(name):
            self.assertEqual(name, "questions.json")
            return get(name)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "test-runs"
            root.mkdir()
            archive = root / "history.json"
            archive.write_bytes(
                json_bytes(
                    {
                        "version": 1,
                        "assignments": {},
                        "sha256": test_spend._digest({}),
                        "totals": test_spend._summary({}),
                    }
                )
            )

            def not_paid():
                self.fail("Paid transport was constructed")

            with patch.object(study, "locked", side_effect=agent_only):
                reg = study.prepare()["registration"]
                with self.assertRaisesRegex(ValueError, "full"):
                    study.launch(
                        reg, Decimal("0.49"), not_paid, root=root, archive=archive
                    )
                with (
                    patch.object(test_spend, "TEST_LIMIT", Decimal("0.49")),
                    self.assertRaisesRegex(ValueError, "exceed"),
                ):
                    study.launch(
                        reg, Decimal("0.50"), not_paid, root=root, archive=archive
                    )
                record = study.launch(
                    reg, Decimal("0.50"), lambda: provider, root=root, archive=archive
                )
                self.assertEqual(record["attempted"], 1)
                self.assertEqual(record["released"], 0)
                self.assertIsNotNone(record["stopped_on"])
                self.assertEqual(
                    record,
                    study.launch(
                        reg, Decimal("0.50"), not_paid, root=root, archive=archive
                    ),
                )
            audit = test_spend.report(root, archive, require_terminal=True)
            self.assertEqual(audit["calls"], provider.calls)
            self.assertEqual(Decimal(audit["outstanding_usd"]), 0)

            def reader_only(name):
                if "outcomes" in name:
                    self.fail("Blind grader could see realized outcomes")
                return get(name)

            dest = Path(tmp) / "packet"
            with patch.object(study, "locked", side_effect=reader_only):
                reports = grade.reader(root)
                grade.packet(dest, reports)
            sheet = grade.blank(reports)
            for row in sheet.values():
                for group in grade.GROUPS:
                    for mark in row[group]:
                        mark["points"] = 0

            def sealed(name):
                if "outcomes" in name:
                    self.assertTrue((dest / "operator/signed-grades.json").exists())
                return get(name)

            with patch.object(study, "locked", side_effect=sealed):
                result = grade.score(dest, reports, json_bytes(sheet))
            self.assertEqual(
                result["mean"], {"pre": 0, "forward_process": 0, "realized": 0}
            )
            self.assertEqual(len(result["cases"]), 2)
            self.assertEqual(
                json.loads((dest / "operator/comparison.json").read_text()), result
            )
