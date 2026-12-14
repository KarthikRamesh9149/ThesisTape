"""Audit expense and attribution without opening real provider credentials."""

import json
import unittest
from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory

from evaluations.financegym_v2 import preparation_spend as prep
from evaluations.financegym_v2 import quality_account as qa
from evaluations.financegym_v2.evaluator import development_results as grades


def data(name):
    return json.loads((prep.BASE / (name + ".json")).read_bytes())


class ClosedResearchTests(unittest.TestCase):
    def setUp(self):
        self.rows = data("quality-receipts")
        self.cited = data("quality-excerpts")
        self.outcomes = data("resolutions")

    def test_cumulative_increment_counted_exactly_once(self):
        report = prep.report()
        paid = sum(D(v["cost"]) for v in self.rows["rows"].values())
        self.assertEqual(paid + D("0.0045057"), D(report["settled_estimate_usd"]))
        self.assertEqual(
            D(report["closing_exposure_usd"]),
            D("142.924748175") + paid + D("0.0045057") + D("0.001302125"),
        )
        self.assertEqual(
            D(report["remaining_incremental_usd"])
            + D(report["maximum_preparation_exposure_usd"]),
            D(data("quality-authority")["funded_study_limit_usd"]),
        )
        self.assertGreaterEqual(D(report["remaining_incremental_usd"]), D(0))
        self.assertEqual(report["outstanding_usd"], "0.001302125")
        with self.assertRaisesRegex(ValueError, "Reconcile"):
            prep.require_reconciled(as_recorded=True)
        row = deepcopy(
            next(r for r in self.rows["rows"].values() if r["state"] == "blocked")
        )
        row["unresolved"]["reservation_usd"] = "0"
        with self.assertRaises(ValueError):
            qa.blocked(row, data("quality-authority")["model_allowlist"], D(".32"))
        self.assertEqual(len(self.rows["rows"]), 30)
        self.assertEqual(
            report["calls"],
            2 + sum(len(v["calls"]) for v in self.rows["rows"].values()),
        )
        self.assertTrue(self.rows["closed"])
        self.assertFalse(self.rows["pending"])

    def test_current_hold_prevents_another_legacy_commitment(self):
        from unittest.mock import patch

        from evaluations.financegym_v2 import provider_settlement, test_spend

        with (
            TemporaryDirectory() as empty,
            patch.object(provider_settlement, "EVIDENCE", Path(empty)),
            patch.object(test_spend, "_merged", return_value=({}, set())),
            self.assertRaisesRegex(ValueError, "Reconcile the open preparation"),
        ):
            test_spend.check_commitment("fixture", D("0.00001"), root=test_spend.RUNS)

    def test_tamper_reservation_identity_and_model(self):
        calls = next(r["calls"] for r in self.rows["rows"].values() if r["calls"])
        models = data("quality-authority")["model_allowlist"]
        for key, value in [
            ("model", "absent"),
            ("count", 0),
            ("reservation_usd", "0"),
            ("estimated_model_cost_usd", "0"),
        ]:
            altered = deepcopy(calls)
            altered[0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                qa.charges(altered, D(".32"), set(), models)
        for row, cap in [(calls + calls, D(1)), (calls, D("0.000001"))]:
            with self.assertRaises(ValueError):
                qa.charges(row, cap, set(), models)
        with TemporaryDirectory() as folder:
            f = Path(folder) / "quality-receipts.json"
            f.write_bytes((prep.BASE / f.name).read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "Changed"):
                qa.pinned(f, qa.CLOSED)

    def test_withheld_reports_score_zero_and_no_survivor_bias(self):
        result = grades.evaluate(self.rows, self.cited, self.outcomes)
        self.assertEqual(result, data("development"))
        self.assertEqual(set(result["attempts"]), set(self.rows["rows"]))
        for r in result["attempts"].values():
            if not r["released"]:
                self.assertFalse(
                    r["useful"]
                    or r["reasoning"]
                    or r["historical"]
                    or r["correct_direction"]
                )
        self.rows["rows"].pop(next(k for k in self.rows["rows"] if k not in self.cited))
        with self.assertRaises((ValueError, KeyError)):
            grades.evaluate(self.rows, self.cited, self.outcomes)

    def test_hindsight_and_ineligible_quotes(self):
        key = next(iter(self.cited))
        rev, _, case, _ = key.split("/")
        future = deepcopy(self.outcomes)
        future[rev]["events"][case]["available"] = self.rows["rows"][key]["ticket"][
            "cutoff"
        ]
        with self.assertRaisesRegex(ValueError, "separately"):
            grades.evaluate(self.rows, self.cited, future)
        future = deepcopy(self.outcomes)
        future[rev]["review_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "assessment drift"):
            grades.evaluate(self.rows, self.cited, future)
        for p in self.cited[key]["sources"].values():
            p["available"] = "2099-12-23"
        with self.assertRaisesRegex(ValueError, "late evidence"):
            grades.evaluate(self.rows, self.cited, self.outcomes)
