"""Development and benchmark funding gates share an immutable, deduplicated history."""

from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from evaluations.financegym_v2 import astra_spend as spend
from evaluations.financegym_v2 import batch, fresh_spend
from scripts.run_checkpoint import load_receipt

ROOT = batch.RUN.parent
HISTORY = ROOT / spend.NAME


class DevelopmentCosts(TestCase):
    def test_receipts_cannot_be_omitted_or_reset(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            with self.assertRaisesRegex(ValueError, "Missing development history"):
                spend.reconcile(spend.OPENING, root, {"previous"})
            (root / spend.NAME).mkdir()
            for amount, known in [(D(0), {"previous"}), (spend.OPENING, set())]:
                with self.assertRaisesRegex(ValueError, "Missing development history"):
                    spend.reconcile(amount, root, known)
            with (
                patch.object(
                    spend,
                    "pinned",
                    return_value={
                        "cap": "83",
                        "settled_opening": str(spend.OPENING),
                        "id": spend.NAME,
                        "observed_credits": str(spend.LIMIT),
                        "retained_prior": str(fresh_spend.RETAINED),
                    },
                ),
                self.assertRaisesRegex(ValueError, "Missing or additional"),
            ):
                spend.reconcile(spend.OPENING, root, {"prior"})

    def test_no_credit_or_replacement_for_a_service_failure(self):
        incident = spend.FAILED
        with self.assertRaisesRegex(ValueError, "Unrecognised pending"):
            fresh_spend._failed_request(
                Path("work"), {}, {}, {}, {}, "other", set(), incident=incident
            )
        plan = {
            "tickets": [{"case": incident.case, "arm": "adaptive", "cap_usd": ".85"}]
        }
        row = {
            "state": "interrupted",
            "attempts": {"primary": {}},
            "release": None,
            "cost": ".04",
            "peak": ".12",
        }
        close = {"registration": incident.registration, "rows": {incident.case: row}}
        for change in (
            {"release": "published"},
            {"state": "qualified"},
            {"attempts": {"primary": {}, "recovery": {}}},
            {"peak": ".097"},
        ):
            with (
                patch.dict(row, change),
                self.assertRaisesRegex(ValueError, "Invalid service failure"),
            ):
                spend._audit(Path("work"), close, plan, set())

    def test_interrupted_prefix_must_stay_in_result(self):
        old = {
            "registration": "signature",
            "pending": ["a"],
            "closed": False,
            "rows": {},
        }
        saved = {
            "reg": "signature",
            "old": "old",
            "previous": {"a": {"preserve": {"lead.memo": "receipt"}, "cost": ".03"}},
        }
        call = {"stage": "lead.memo", "receipt": "receipt", "cost": ".03"}
        result = {
            "registration": "signature",
            "continuation": "signature",
            "previous_stop": "old",
            "rows": {"a": {"attempts": {"primary": {"calls": [call]}}}},
        }
        with patch.object(spend, "pinned", side_effect=[saved, old] * 3):
            spend._continuation(Path("work"), result, Path("source"), 1)
            for bad in ({"receipt": "unrelated"}, {"cost": "0"}):
                with (
                    patch.dict(call, bad),
                    self.assertRaisesRegex(ValueError, "pre-interruption"),
                ):
                    spend._continuation(Path("work"), result, Path("source"), 1)

    @skipUnless(
        (HISTORY / f"wave-{len(spend.CLOSED):02d}" / "close.json").is_file(),
        "Private development logs",
    )
    def test_full_exposure_and_earlier_id_reuse(self):
        total, hold = batch.current_exposure()
        self.assertEqual(hold, fresh_spend.RETAINED + spend.FAILED.maximum)
        self.assertEqual(hold, D("0.1008425"))
        self.assertEqual(total, D("188.2945944"))
        self.assertEqual(spend.LIMIT - (total - spend.OPENING) - hold, D("62.1768547"))
        rec = next((HISTORY / "wave-01").rglob("receipts/*.json"))
        with self.assertRaisesRegex(ValueError, "Repeated development receipt"):
            spend.reconcile(
                spend.OPENING, ROOT, {load_receipt(rec)["ids"]["response_id"]}
            )
        with (
            patch.object(spend, "CLOSED", spend.CLOSED[:-1]),
            self.assertRaisesRegex(ValueError, "Missing or additional"),
        ):
            spend.reconcile(spend.OPENING, ROOT, {"previous"})

    @skipUnless(
        (HISTORY / "wave-01" / "close.json").is_file(), "Private development logs"
    )
    def test_changing_the_receipt_model_is_detected(self):
        original = fresh_spend.load_receipt

        def changed(path):
            value = original(path)
            if value["stage"] == "forecast.analyze" and "adaptive" in path.parts:
                value["provider"]["model"] = "gpt-6.2-astra"
            return value

        with (
            patch.object(fresh_spend, "load_receipt", side_effect=changed),
            self.assertRaisesRegex(ValueError, "Unverified development receipt"),
        ):
            spend.reconcile(spend.OPENING, ROOT, {"prior"})
