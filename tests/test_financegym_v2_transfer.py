"""Prospective transfer registration, isolation, spend and blind scoring. No network."""

import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from evaluations.financegym_v2.evaluator import (
    transfer_grade as grade,
)
from evaluations.financegym_v2.evaluator import (
    transfer_study as study,
)
from evaluations.financegym_v2.evidence import Passage
from scripts.sol_baseline import json_bytes
from scripts.sol_provider import Result


class TransferTests(unittest.TestCase):
    def test_budget_refusal_and_receipt_replay(self):
        calls = []

        class Expensive:
            def count(self, request):
                calls.append(request)
                return 1200

            def generate(self, payload):
                return Result(
                    {
                        "id": f"mock-response-{len(calls)}",
                        "status": "completed",
                        "model": payload["model"],
                        "service_tier": "default",
                        "usage": {
                            "input_tokens": 1200,
                            "input_tokens_details": {"cached_tokens": 0},
                            "output_tokens": 10,
                            "total_tokens": 1210,
                        },
                        "output": [
                            {
                                "role": "assistant",
                                "type": "message",
                                "content": [{"type": "output_text", "text": "{}"}],
                            }
                        ],
                    },
                    f"mock-request-{len(calls)}",
                    0,
                )

        passage = Passage(
            "Historical edition",
            "https://example.org/p#page=1",
            "https://example.org/p",
            "test",
            "2020-01-01",
            "publisher_pdf",
            "p. 1",
            "Example",
        )
        seen = []
        allowed = study.locked

        def agent_only(name):
            seen.append(name)
            if name != "agent.json":
                raise AssertionError("Generation opened evaluator material")
            return allowed(name)

        real_guard = study.test_spend.test_budget

        def guarded(remaining, *, tranche):
            return real_guard(
                remaining,
                tranche=tranche,
                root=tranche.parent.parent,
                archive=tranche.parent.parent / "archive.json",
            )

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(study, "corpus", return_value=(passage,)),
            patch.object(study, "locked", side_effect=agent_only),
            patch.object(study.test_spend, "test_budget", side_effect=guarded) as guard,
        ):
            sandbox = Path(tmp)
            root = sandbox / "nov26" / "transfer-pilot"
            audit = {
                "version": 1,
                "sha256": study.test_spend._digest({}),
                "assignments": {},
                "totals": study.test_spend._summary({}),
            }
            (sandbox / "archive.json").write_bytes(json_bytes(audit))
            reg = study.plan()["registration"]
            with self.assertRaisesRegex(ValueError, "exceeds authorized"):
                study.launch(
                    reg, Decimal("1.49"), lambda: self.fail("unfunded"), root=root
                )
            guard.assert_not_called()
            results = study.launch(reg, Decimal("1.50"), Expensive, root=root)
            self.assertEqual(len(results), 6)
            self.assertTrue(
                all(
                    r["state"] == "failed"
                    and 0 < Decimal(r["cost_usd"]) <= Decimal("0.25")
                    for r in results.values()
                )
            )
            guard.assert_called_once_with(Decimal("1.50"), tranche=root)
            self.assertGreaterEqual(len(calls), 6)
            replay = study.launch(
                reg,
                Decimal("1.50"),
                lambda: self.fail("terminal replay cannot dispatch"),
                root=root,
            )
            self.assertEqual(replay, results)
            self.assertEqual(guard.call_count, 1)
            totals = study.test_spend.report(
                sandbox, sandbox / "archive.json", require_terminal=True
            )
            self.assertEqual(totals["assignments"], 6)
            self.assertEqual(Decimal(totals["outstanding_usd"]), 0)
            self.assertEqual(
                Decimal(totals["settled_estimate_usd"]),
                sum(Decimal(r["cost_usd"]) for r in results.values()),
            )
            self.assertEqual(set(seen), {"agent.json"})
            self.assertEqual(len(list(root.glob("*/*/run.json"))), 6)

    def test_grades_are_blind_sealed_and_missing_outputs_are_zero(self):
        text = "A smaller increase in June is my base case."
        results = {
            (row["case"], row["arm"]): text
            if row["case"] == "cpi" and row["arm"] == "team"
            else ""
            for row in study.plan()["assignments"]
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "packet"
            original = study.locked

            def hide(name):
                if name == "grading.json":
                    raise AssertionError("Opened realized outcomes before sealing")
                return original(name)

            with patch.object(study, "locked", side_effect=hide):
                grade.prepare(root, results)
            reports = json.loads((root / "reader/reports.json").read_text())
            blank = json.loads((root / "reader/sheet.json").read_text())
            for token, row in blank.items():
                self.assertNotIn("arm", reports[token])
                for group in ("pre", "forward_process"):
                    for mark in row[group]:
                        mark.update(points=0)
                if reports[token]["memo"]:
                    row.update(direction="smaller", direction_quote=text)
            rejected = json.loads(json.dumps(blank))
            first = next(k for k in rejected if not reports[k]["memo"])
            rejected[first]["pre"][0].update(points=1, quote="invented quote")
            with self.assertRaises(ValueError):
                grade.score(root, json_bytes(rejected), results)
            self.assertFalse((root / "operator/signed-grades.json").exists())

            def require_seal(name):
                if name == "grading.json":
                    self.assertTrue((root / "operator/signed-grades.json").is_file())
                return original(name)

            with patch.object(study, "locked", side_effect=require_seal):
                score = grade.score(root, json_bytes(blank), results)
            self.assertEqual(score["arm_means"]["team"]["realized"], 1 / 3)
            self.assertEqual(score["arm_means"]["single"]["realized"], 0)
            with self.assertRaisesRegex(ValueError, "already sealed"):
                grade.score(root, json_bytes(blank) + b"\n", results)
