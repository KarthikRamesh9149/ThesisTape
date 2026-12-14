import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from evaluations.financegym_v2.evaluator.repair21 import window as w
from scripts.run_checkpoint import publish
from scripts.sol_provider import OpenAIResponses


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.rules, self.ids = w.recorded_schedule()
        self.rows = {
            s: {"identity": v, "calls": [], "state": "open"}
            for s, v in self.ids.items()
        }
        self.first, self.second = list(self.rows)[:2]

    def test_history_does_not_authorize_a_changed_engine(self):
        with patch.object(w.pilot, "registration", return_value="changed"):
            with self.assertRaisesRegex(ValueError, "Changed plan or workflow"):
                w.plan()
            self.assertEqual(w.recorded_schedule(), (self.rules, self.ids))
        with patch.object(
            w.pilot, "registration", return_value=self.rules["registration"]
        ):
            self.assertEqual(w.plan(), (self.rules, self.ids))

    def test_verifying_a_missing_closure_cannot_recreate_it(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(w, "DOCS", Path(temp)):
            (w.DOCS / "manifest.json").write_bytes(
                (
                    Path(w.__file__).resolve().parents[2]
                    / "research/repair21/manifest.json"
                ).read_bytes()
            )
            with self.assertRaises((ValueError, OSError)):
                w.recorded_schedule()
            self.assertFalse((w.DOCS / "closed.json").exists())
            (w.DOCS / "closed.json").write_bytes(b"{}")
            with self.assertRaises(ValueError):
                w.recorded_schedule()

    def check(self):
        return w.exposure(self.ids, self.rules, self.rows)

    def test_open_slots_max_and_tampering(self):
        self.assertEqual(self.check(), Decimal("4.80"))
        self.rules["maximum"]["B"] = "2.559999"
        with self.assertRaises(ValueError):
            self.check()
        self.rules["maximum"]["B"] = "2.56"
        self.rows[self.first]["identity"] = "near duplicate"
        with self.assertRaises(ValueError):
            self.check()
        self.rows["pilot/official/single"] = self.rows.pop(self.first)
        with self.assertRaises(ValueError):
            self.check()

    def sample(self):
        return {
            "stage": "lead.memo",
            "model": w.MODEL,
            "input": 500,
            "output": 1000,
            "response": None,
        }

    def test_rejected_or_uncertain_does_not_clear_or_retry(self):
        call = self.sample()
        self.rows[self.first]["calls"] = [call]
        self.assertEqual(self.check(), Decimal("4.80"))
        for stage in ("review.initial", "lead.memo"):
            self.rows[self.first]["calls"] = [call, {**call, "stage": stage}]
            with self.assertRaises(ValueError):
                self.check()
        self.rows[self.first]["calls"] = [call]
        self.rows[self.first]["state"] = "closed"
        with self.assertRaises(ValueError):
            self.check()

    def test_reverse_order_missing_receipt_duplicate_identity_and_price(self):
        c = self.sample()
        receipt = {
            "model": w.MODEL,
            "service_tier": "default",
            "status": "completed",
            "usage": {
                "input_tokens": 500,
                "input_tokens_details": {},
                "output_tokens": 1000,
            },
        }
        for idx, k in enumerate((self.second, self.first)):
            self.rows[k].update(
                state="closed", calls=[{**c, "response": {**receipt, "id": str(idx)}}]
            )
            self.assertEqual(
                self.check(), Decimal("4.80") - Decimal(".309") * (idx + 1)
            )
        for change in (
            {"id": "0"},
            {"service_tier": "priority"},
            {"usage": {**receipt["usage"], "output_tokens": 1001}},
            {"status": "failed"},
        ):
            self.rows[self.first]["calls"][0]["response"] = {
                **receipt,
                "id": "1",
                **change,
            }
            with self.assertRaises(ValueError):
                self.check()

    def test_cap_boundary_unknown_model_extra_tools(self):
        c = {**self.sample(), "input": 124000}
        self.rows[self.first]["calls"] = [c]
        self.assertEqual(w.reservation_cost(c["input"], 1000, w.MODEL), Decimal(".32"))
        self.assertEqual(self.check(), Decimal("4.8"))
        for update in (
            {"input": 124001},
            {"model": "other"},
            {"tools": ["billable"]},
            {"stage": "new"},
        ):
            self.rows[self.first]["calls"] = [{**c, **update}]
            with self.assertRaises(ValueError):
                self.check()

    def test_public_closure_omits_only_the_private_estimate(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "closed.json"
            public = w.json_bytes({"state": "closed"})
            original = w.json_bytes(
                {"state": "closed", "conditional_owner_estimate": "example"}
            )
            path.write_bytes(original)
            with patch.object(w.subprocess, "check_output", return_value=original):
                w._verify_local_closure(path, public)
                with self.assertRaisesRegex(ValueError, "differs from public"):
                    w._verify_local_closure(path, w.json_bytes({"state": "open"}))
                path.write_bytes(original.replace(b"example", b"changed"))
                with self.assertRaisesRegex(ValueError, "Changed development record"):
                    w._verify_local_closure(path, public)

    def test_ledger_binding_and_abort_before_rename(self):
        closed = w.pinned(
            w.DOCS / "closed.json",
            "118c327b5928a44639a10acfe11053c2b74ceeb71e59b54d604e83192df5d633",
        )
        self.assertEqual(closed["remaining_authority"], "0")
        self.assertEqual(
            {s: r["identity"] for s, r in closed["results"].items()}, self.ids
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "held"
            with w.test_spend.project_guard(root):
                with (
                    self.assertRaisesRegex(ValueError, "Another process owns"),
                    w.test_spend.project_guard(root),
                ):
                    self.fail()
                publish(dest, b"reserved")
                with (
                    patch(
                        "scripts.run_checkpoint.os.replace",
                        side_effect=OSError("power"),
                    ),
                    self.assertRaises(OSError),
                ):
                    publish(dest, b"settled")
            self.assertEqual(dest.read_bytes(), b"reserved")

    def test_local_bad_request_no_transport_retry(self):
        from io import BytesIO

        import scripts.sol_provider as provider

        response = HTTPError(
            "https://example.invalid",
            400,
            "Bad Request",
            {},
            BytesIO(json.dumps({"error": {"code": "invalid_prompt"}}).encode()),
        )
        with patch.object(provider, "build_opener") as opener:
            opener.return_value.open.side_effect = response
            with self.assertRaisesRegex(provider.CaseError, "HTTP 400"):
                OpenAIResponses("offline").generate({"input": "benign offline test"})
            opener.return_value.open.assert_called_once()
