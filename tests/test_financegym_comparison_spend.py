"""Offline audit of the isolated December development comparison."""

from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from evaluations.financegym_v2 import (
    batch,
    development_spend,
    preparation_spend,
    test_spend,
)
from evaluations.financegym_v2 import comparison_spend as costs
from evaluations.financegym_v2.evaluator import affordability
from scripts.run_checkpoint import load


class ComparisonLedgerTests(TestCase):
    def setUp(self):
        self.record = load(costs.DATA)

    def test_reserved_history_still_blocks_other_paid_work(self):
        with self.assertRaisesRegex(
            ValueError, "Reconcile the open preparation dispatch"
        ):
            preparation_spend.require_reconciled(as_recorded=True)
        totals = costs.report()
        self.assertEqual(totals["remaining_authority_usd"], "0")
        self.assertEqual(totals["confirmed_generations"], 27)
        self.assertEqual(totals["settled_estimate_usd"], "0.5287019")
        self.assertEqual(totals["outstanding_usd"], "0")
        self.assertEqual(
            Decimal(totals["settled_estimate_usd"])
            + Decimal(totals["outstanding_usd"])
            + Decimal(self.record["retired"]),
            Decimal("1.28"),
        )

    def test_modified_or_missing_record_cannot_look_like_free_credit(self):
        original = costs.DATA.read_bytes()
        with TemporaryDirectory() as tmp:
            f = Path(tmp) / "costs.json"
            with patch.object(costs, "DATA", f):
                with self.assertRaises(ValueError):
                    costs.report()
                f.write_bytes(original + b"\n")
                with self.assertRaisesRegex(ValueError, "Changed"):
                    costs.report()

    def test_reject_duplicated_or_removed_attempt_and_repriced_usage(self):
        for key, value in (
            ("comparison_limit", "5.0"),
            ("opening_usd", "0"),
            ("prior_holds_usd", []),
            ("closed", False),
            ("settled", "0"),
            ("candidate", "edited"),
        ):
            with self.assertRaises(ValueError):
                costs.reconcile({**self.record, key: value})
        rows = self.record["rows"]
        for seq in (rows[:-1], rows + rows[:1], list(reversed(rows))):
            with self.assertRaises(ValueError):
                costs.reconcile({**self.record, "rows": seq})
        for k, v in [
            ("cost", "0.99"),
            ("model", "wrong"),
            ("input", 1),
            ("max_output", 1),
            ("stage", "new"),
        ]:
            r = deepcopy(self.record)
            r["rows"][0]["calls"][0][k] = v
            with self.assertRaises(ValueError):
                costs.reconcile(r)
        r = deepcopy(self.record)
        r["rows"][0]["calls"].pop()
        with self.assertRaisesRegex(ValueError, "stage"):
            costs.reconcile(r)
        r = deepcopy(self.record)
        r["rows"][1]["state"] = "withheld"
        with self.assertRaisesRegex(ValueError, "release"):
            costs.reconcile(r)
        r = deepcopy(self.record)
        calls = [x for a in r["rows"] for x in a["calls"]]
        calls[1]["response_sha256"] = calls[0]["response_sha256"]
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            costs.reconcile(r)

    def test_added_once_to_full_run_pricing_and_never_subtracted_from_old_held(self):
        d = development_spend.report()
        with (
            patch(
                "evaluations.financegym.spend.report",
                return_value={"settled_estimate_usd": "8", "outstanding_usd": "1"},
            ),
            patch(
                "evaluations.financegym_v2.test_spend.report",
                return_value={"settled_estimate_usd": "2", "outstanding_usd": "0.5"},
            ),
        ):
            self.assertEqual(
                batch._prior_exposure(),
                (
                    Decimal("13.4340723") + Decimal(d["settled_estimate_usd"]),
                    Decimal("1.501302125") + Decimal(d["outstanding_usd"]),
                ),
            )

    def test_legacy_limit_keeps_closed_comparison_charges(self):
        with (
            patch.object(test_spend, "_merged", return_value=({}, set())),
            patch(
                "evaluations.financegym.spend.report",
                # The first comparison alone would fit. Counting both must stop the call.
                return_value={"settled_estimate_usd": "142.10", "outstanding_usd": "0"},
            ),
            patch.object(
                preparation_spend,
                "require_reconciled",
                return_value={"settled_estimate_usd": "0"},
            ),
            self.assertRaisesRegex(ValueError, "cumulative project authority"),
        ):
            test_spend.check_commitment("example", Decimal(".01"))

    def test_cost_scenario_includes_outstanding_commitment_once(self):
        held = Decimal("0.009531500")
        with patch.object(
            batch,
            "_prior_exposure",
            return_value=(
                Decimal("146.3505911")
                + Decimal(development_spend.report()["settled_estimate_usd"]),
                held,
            ),
        ):
            row = affordability.report()
        self.assertEqual(
            Decimal(row["plans"]["78"]["required_funds_including_reserve_and_hold"]),
            Decimal("78") + Decimal("12") + Decimal("6") + held,
        )
