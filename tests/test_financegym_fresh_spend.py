"""The signed project budget follows every first attempt and recovery across restarts."""

import unittest
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from evaluations.financegym_v2 import batch, screen_spend
from evaluations.financegym_v2 import fresh_spend as spend
from scripts.disney_hulu_case import CaseError

OPENING = D("149.1824838")
COST = D("18.3898078")


class FreshReceipts(unittest.TestCase):
    def test_missing_partial_and_extra_groups_do_not_open_the_pool(self):
        with TemporaryDirectory() as tmp:
            parent = Path(tmp)
            with self.assertRaisesRegex(ValueError, "Missing fresh"):
                spend.reconcile(OPENING, parent)
            dest = parent / spend.NAME
            dest.mkdir()
            for i in range(1, len(spend.CLOSED) + 1):
                (dest / f"wave-{i:02d}").mkdir()
            with self.assertRaises((ValueError, OSError, CaseError)):
                spend.reconcile(OPENING, parent)
            (dest / "wave-next").mkdir()
            with self.assertRaisesRegex(ValueError, "New or missing"):
                spend.reconcile(OPENING, parent)

    def test_unsettled_history_propagates_without_reset(self):
        with (
            patch.object(batch, "comparison_opening", return_value=(OPENING, D(".08"))),
            patch.object(
                batch.astra_spend,
                "reconcile",
                return_value=(OPENING + COST + D("1.15"), D(".04")),
            ) as more,
            patch.object(
                spend, "reconcile", return_value=(OPENING + COST, spend.RETAINED)
            ) as replay,
        ):
            self.assertEqual(
                batch.current_exposure(),
                (OPENING + COST + D("1.15"), D(".08") + spend.RETAINED + D(".04")),
            )
            replay.assert_called_once_with(OPENING, batch.RUN.parent, checked_ids=set())
            more.assert_called_once_with(OPENING + COST, batch.RUN.parent, set())

    @unittest.skipUnless(
        (
            batch.RUN.parent
            / spend.NAME
            / f"wave-{len(spend.CLOSED):02d}"
            / "close.json"
        ).is_file(),
        "Private metered development receipts",
    )
    def test_repeatable_full_charge_including_nonrelease_and_legacy(self):
        expected = OPENING + COST
        with patch.object(
            batch.astra_spend, "reconcile", side_effect=lambda prior, *_: (prior, D(0))
        ):
            self.assertEqual(batch.current_exposure(), (expected, spend.RETAINED))
        self.assertEqual(
            spend.reconcile(OPENING, batch.RUN.parent), (expected, spend.RETAINED)
        )
        self.assertGreaterEqual(
            screen_spend.PROJECT_LIMIT
            - expected
            - spend.RETAINED
            - screen_spend.CONTINGENCY,
            D(0),
        )
        self.assertEqual(
            screen_spend.PROJECT_LIMIT - expected - spend.RETAINED, D("74.2646364")
        )
        with self.assertRaisesRegex(ValueError, "inconsistent cohort"):
            spend.reconcile(expected, batch.RUN.parent)
        paid_file = next((batch.RUN.parent / spend.NAME).rglob("receipts/*.json"))
        paid_id = spend.load_receipt(paid_file)["ids"]["response_id"]
        with (
            patch.object(spend, "_screen_ids", return_value={paid_id}),
            self.assertRaisesRegex(ValueError, "Repeated development receipt"),
        ):
            spend.reconcile(OPENING, batch.RUN.parent)
        original = spend.load_receipt

        def corrupt(path):
            doc = original(path)
            if "recovery" in path.parts:
                doc["provider"]["usage"]["output_tokens"] += 1
            return doc

        with (
            patch.object(spend, "load_receipt", side_effect=corrupt),
            self.assertRaisesRegex(ValueError, "Unverified development receipt"),
        ):
            spend.reconcile(OPENING, batch.RUN.parent)

        def changed(path):
            data = original_read(path)
            if "v1" in path.parts and path.name.startswith("provider-request-"):
                data["stage"] = "wrong"
            return data

        original_read = spend.load
        with (
            patch.object(spend, "load", side_effect=changed),
            self.assertRaisesRegex(ValueError, "Unverified development receipt"),
        ):
            spend.reconcile(OPENING, batch.RUN.parent)

        with (
            patch.object(spend, "RETAINED", D(0)),
            self.assertRaisesRegex(ValueError, "Missing reserved cost"),
        ):
            spend.reconcile(OPENING, batch.RUN.parent)
        with (
            patch.object(spend, "STOPPED_RUN", "0" * 64),
            self.assertRaisesRegex(ValueError, "Unverified service failure"),
        ):
            spend.reconcile(OPENING, batch.RUN.parent)

    def test_unknown_pending_request_is_never_a_known_rejection(self):
        with self.assertRaisesRegex(ValueError, "Unrecognised pending"):
            spend._failed_request(Path("no-files"), {}, {}, {}, {}, "other", set())

    def test_rejection_counts_against_both_available_limits(self):
        retained = spend.RETAINED
        args = {
            "project_limit": OPENING + D("2.50"),
            "prior_settled": OPENING,
            "outstanding": retained,
            "other_allocations": D(1),
            "credits_available": D("1.50") - retained,
            "approved": D("1.50"),
            "requested": D("1.50") - retained,
        }
        self.assertTrue(batch.pilot.fundable(**args))
        args["requested"] += D(".0000001")
        self.assertFalse(batch.pilot.fundable(**args))
        self.assertFalse(batch.pilot.fundable(**{**args, "credits_available": D(10)}))
        self.assertFalse(
            batch.pilot.fundable(**{**args, "project_limit": OPENING + D(10)})
        )
