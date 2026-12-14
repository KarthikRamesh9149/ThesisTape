import unittest
from copy import deepcopy
from decimal import Decimal

from evaluations.financegym_v2.evaluator import berkshire_regression as regression
from scripts.run_checkpoint import load


class BerkshireRegressionTests(unittest.TestCase):
    def test_two_reported_years_and_missing_operand(self):
        source = {"edition": "https://example.test/earnings.pdf", "locator": "p. 2"}
        packet = {
            "P2": {
                **source,
                "text": "An analysis of operating earnings follows (dollar amounts are in millions). Insurance-underwriting $ 2,263 $ 1,247.",
            },
            "P20": {**source, "text": "Operating earnings $11,598 $10,043."},
        }
        result = regression._verified_calculations(packet)
        self.assertEqual(
            Decimal(result["C1"]["value"]).quantize(Decimal(".01")), Decimal("19.51")
        )
        self.assertEqual(
            Decimal(result["C4"]["value"]).quantize(Decimal(".01")), Decimal("65.34")
        )
        self.assertEqual(
            (result["C2"]["value"], result["C3"]["value"]), ("1016", "1555")
        )
        packet["P20"]["text"] = "Operating earnings $11,598."
        with self.assertRaisesRegex(ValueError, "verifier"):
            regression._verified_calculations(packet)

    def test_foreign_checkpoint_refused(self):
        with self.assertRaisesRegex(ValueError, "exact archived"):
            regression.evaluate({}, {}, ())

    def test_private_receipt_replay_when_present(self):
        folder = (
            regression.test_spend.RUNS
            / "nov26"
            / f"web-{regression.REGISTRATION}-pilot"
            / "berkshire-2024q2"
            / "team"
        )
        if not (folder / "run.json").exists():
            self.skipTest("Private public-web checkpoint unavailable")
        report = regression.audit()
        self.assertEqual(report["original_state"], "withheld")
        self.assertEqual(set(report["new_route"]["obligations"]), {"R2"})
        self.assertNotIn("research.arithmetic_repair", report["original_calls"])
        self.assertEqual(report["matched_reviewed_passages"], 24)
        self.assertIsNone(report["new_release_decision"])
        record, result = load(folder / "run.json"), load(folder / "result.json")
        corrupt = deepcopy(result)
        corrupt["state"] = "complete"
        with self.assertRaisesRegex(ValueError, "exact archived"):
            regression.evaluate(record, corrupt, ())
        with self.assertRaisesRegex(ValueError, "evidence missing"):
            regression.evaluate(record, result, ())
