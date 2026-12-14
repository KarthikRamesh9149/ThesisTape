"""A closed test or a restart cannot refresh the shared authority."""

import unittest
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from evaluations.financegym_v2 import batch
from evaluations.financegym_v2 import screen_spend as screen
from scripts.disney_hulu_case import CaseError


class ScreenAccountingTests(unittest.TestCase):
    def test_missing_or_changed_private_proof_stops_accounting(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises((CaseError, OSError, ValueError)):
                screen.reconcile(D(0), root)
            (root / "TT-POOL-20261213-95.json").write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "Changed development record"):
                screen.reconcile(D(0), root)

    @unittest.skipUnless(
        (screen.RUNS.parent / "dec14-last/all-attempts.json").is_file(),
        "private development receipts",
    )
    def test_first_attempts_including_incomplete_count_once(self):
        prior, outstanding = batch.settled_history()
        self.assertEqual(outstanding, 0)
        self.assertEqual(prior, D("147.8849103"))
        settled = prior + D("1.2975735")
        self.assertEqual(batch.comparison_opening(), (settled, D(0)))
        self.assertEqual(screen.reconcile(prior), settled)
        self.assertEqual(
            screen.PROJECT_LIMIT - settled - screen.CONTINGENCY, D("80.6968092")
        )
        with self.assertRaisesRegex(ValueError, "opening balance"):
            screen.reconcile(settled)
        with (
            patch.object(
                screen, "load_receipt", side_effect=CaseError("missing receipt")
            ),
            self.assertRaisesRegex(CaseError, "missing receipt"),
        ):
            screen.reconcile(prior)
        original = screen.load_receipt

        def corrupt(path):
            doc = original(path)
            if doc["provider"]["status"] == "incomplete":
                doc["provider"]["usage"]["output_tokens"] -= 1
            return doc

        with (
            patch.object(screen, "load_receipt", side_effect=corrupt),
            self.assertRaisesRegex(ValueError, "changed or repeated"),
        ):
            screen.reconcile(prior)
