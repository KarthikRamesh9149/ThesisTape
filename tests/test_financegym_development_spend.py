"""The spending cap includes every comparison and preserves the older reservations."""

from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from evaluations.financegym_v2 import (
    batch,
    comparison_spend,
)
from evaluations.financegym_v2 import (
    development_spend as costs,
)
from evaluations.financegym_v2.evaluator import affordability
from evaluations.financegym_v2.quality_account import pinned


def studies():
    opening = costs.BASE + D(comparison_spend.report()["settled_estimate_usd"])
    for name, hashes in costs.STUDIES.items():
        plan, record, ops = [
            pinned(costs.ROOT / name / (f + ".json"), h)
            for f, h in zip(
                ("registration", "receipts", "operations"), hashes, strict=True
            )
        ]
        yield plan, record, ops, opening
        opening += D(record["settled"])


def verify(plan, record, ops, opening):
    return costs.reconcile(plan, record, ops, opening, set(), set())


class DevelopmentSpending(TestCase):
    def test_unmatched_attempt_cannot_release_reserved_funds(self):
        plan, record, ops, amount = next(studies())
        self.assertEqual(record["rows"][-1]["state"], "interrupted")
        self.assertEqual(verify(plan, record, ops, amount), D("0.4759016"))
        for key, edit in (
            ("unmatched_dispatches", 1),
            ("trace_count", 21),
            ("pending_generations", 1),
            ("permission_to_resume", True),
            ("unused_case_capacity", "0.55"),
        ):
            changed = deepcopy(record)
            changed["interruption"][key] = edit
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(plan, changed, ops, amount)

    def test_total_does_not_reopen_credit_or_duplicate_earlier_attempts(self):
        latest = costs.report()
        first = comparison_spend.report()
        incremental = sum(D(x["settled"]) for _, x, _, _ in studies())
        total = D(first["settled_estimate_usd"]) + incremental
        self.assertGreater(incremental, 0)
        self.assertEqual(D(latest["settled_estimate_usd"]), total)
        self.assertEqual(total + D(latest["unused_usd"]), D(5))
        self.assertEqual(latest["outstanding_usd"], "0")
        self.assertEqual(latest["remaining_authority_usd"], "0")
        self.assertEqual(
            latest["confirmed_generations"],
            27 + sum(v["confirmed_generations"] for _, _, v, _ in studies()),
        )
        with (
            patch(
                "evaluations.financegym.spend.report",
                return_value={
                    "settled_estimate_usd": "138.9301349",
                    "outstanding_usd": "0.008229375",
                },
            ),
            patch(
                "evaluations.financegym_v2.test_spend.report",
                return_value={
                    "settled_estimate_usd": "3.9863839",
                    "outstanding_usd": "0",
                },
            ),
        ):
            settled, reserved = batch._prior_exposure()
            self.assertEqual(reserved, D("0.009531500"))
            self.assertEqual(settled + reserved, costs.BASE + total)
            self.assertLessEqual(settled + reserved, costs.MAXIMUM)
            self.assertEqual(affordability.report()["paired_development"], latest)

    def test_missing_or_changed_study_data_interrupts_pricing(self):
        with TemporaryDirectory() as tmp:
            with patch.object(costs, "ROOT", Path(tmp)), self.assertRaises(ValueError):
                costs.report()
            for name in costs.STUDIES:
                f = Path(tmp) / name
                f.mkdir()
                for filename in (
                    "registration.json",
                    "receipts.json",
                    "operations.json",
                ):
                    real = (costs.ROOT / name / filename).read_bytes()
                    (f / filename).write_bytes(real + b"\n")
                    with (
                        patch.object(costs, "ROOT", Path(tmp)),
                        self.assertRaisesRegex(ValueError, "Changed"),
                    ):
                        costs.report()
                    (f / filename).write_bytes(real)
            with patch.object(costs, "ROOT", Path(tmp)):
                costs.report()

    def test_no_new_limit_reassignment_or_edited_opening(self):
        for p, r, o, a in studies():
            self.assertEqual(verify(p, r, o, a), D(r["settled"]))
            for k, v in (
                ("owner_maximum_usd", "10"),
                ("opening_usd", "0"),
                ("old_held_usd", []),
                ("max_exposure_usd", "999"),
            ):
                with self.subTest(k=k), self.assertRaises(ValueError):
                    verify({**p, k: v}, r, o, a)
            for bad in (r["rows"][:-1], r["rows"][::-1], r["rows"][:1] * 4):
                with self.assertRaises(ValueError):
                    verify(p, {**r, "rows": bad}, o, a)
            for field, value in (
                ("settled", "0"),
                ("retired", "5"),
                ("closed", False),
                ("held", "0.01"),
            ):
                with self.assertRaises(ValueError):
                    verify(p, {**r, field: value}, o, a)
            with self.assertRaises(ValueError):
                verify(p, r, {**o, "release_count": -1}, a)
            known = {(t["question"], t["cutoff"]) for t in p["assignments"]}
            with self.assertRaises(ValueError):
                costs.reconcile(p, r, o, a, set(), known)

    def test_repricing_each_generation_and_cross_run_duplicates(self):
        for p, r, o, a in studies():
            row = next(i for i, v in enumerate(r["rows"]) if v["calls"])
            for key, value in (
                ("reserved", "0"),
                ("cost", "0.66"),
                ("input", 1),
                ("max_output", 1),
                ("stage", "bad"),
                ("model", "unknown"),
                ("response_sha256", ""),
            ):
                changed = deepcopy(r)
                changed["rows"][row]["calls"][0][key] = value
                with self.subTest(k=key), self.assertRaises(ValueError):
                    verify(p, changed, o, a)
            ident = r["rows"][row]["calls"][0]["response_sha256"]
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                costs.reconcile(p, r, o, a, {ident}, set())
            altered = deepcopy(o)
            altered["rows"][row]["peak_case_usd"] = "0"
            with self.assertRaises(ValueError):
                verify(p, r, altered, a)
