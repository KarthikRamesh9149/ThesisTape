"""No network, keys or provider calls. A local resolution can never reopen an old study."""

import csv
import json
import tempfile
import unittest
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from evaluations.financegym_v2 import batch, preparation_spend
from evaluations.financegym_v2 import provider_settlement as settlement
from evaluations.financegym_v2.evidence import digest


class ProviderSettlementTests(unittest.TestCase):
    def setUp(self):
        self.day = settlement.DEC
        self.start = int(
            datetime.fromisoformat(self.day).replace(tzinfo=UTC).timestamp()
        )
        self.amounts = Counter(requests=50, input=4800, output=1000)
        self.minutes = {self.start: self.amounts}
        self.empty = {"num_model_requests": "", "input_tokens": "", "output_tokens": ""}
        self.rows = [
            {
                **self.empty,
                "start_time": str(self.start + 60 * i),
                "end_time": str(self.start + 60 * i + 60),
            }
            for i in range(1440)
        ]
        self.rows[0].update(
            num_model_requests="50",
            input_tokens="4800",
            output_tokens="1000",
            input_uncached_tokens="4800",
            input_text_tokens="4800",
            output_text_tokens="1000",
            input_cached_tokens="0",
            model=settlement.LUNA,
            batch="False",
            service_tier="incentivized-tier",
            user_id="user",
            project_id="project",
            api_key_id="key",
        )
        self.bill = [
            {
                "start_time": str(self.start),
                "end_time": str(self.start + 86400),
                "api_key_id": "key",
                "organization_id": "org",
                "quantity_unit": "tokens",
                "line_item": f"{settlement.LUNA}, {field}",
                "amount_currency": "usd",
                "amount_value": "0E-6176",
                "quantity": str(self.amounts[field]),
            }
            for field in settlement.LINES
        ]

    def activity(self, rows):
        return settlement._activity(self.day, rows, self.minutes)

    def costs(self, rows):
        return settlement._costs(self.day, rows, "key", self.amounts)

    def test_match_all_fields_and_no_repricing(self):
        self.assertEqual(
            self.activity(self.rows), (("key", "project", "user"), self.amounts)
        )
        self.assertEqual(self.costs(self.bill), "org")

    def test_missing_duplicate_or_shifted_minute(self):
        for rows in (
            self.rows[:-1],
            self.rows + [self.rows[0]],
            [self.rows[0], self.rows[0], *self.rows[2:]],
        ):
            with self.assertRaises(ValueError):
                self.activity(rows)
        self.rows[2]["output_tokens"] = "20"
        with self.assertRaises(ValueError):
            self.activity(self.rows)

    def test_no_inference_from_a_missing_or_nonmatching_generation(self):
        for delta in (
            self.empty,
            {"num_model_requests": "51"},
            {"input_tokens": "4801"},
            {"output_tokens": "999"},
            {"input_cached_tokens": "2"},
            {"output_tokens": "1000.01"},
            {"input_audio_tokens": "1"},
            {"service_tier": "default"},
            {"model": "other"},
            {"batch": "True"},
            {"project_id": ""},
            {"api_key_id": ""},
        ):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                self.activity([{**self.rows[0], **delta}, *self.rows[1:]])

    def test_activity_cannot_cross_keys(self):
        self.minutes[self.start] = Counter(requests=49, input=4800, output=1000)
        self.rows[0]["num_model_requests"] = "49"
        self.rows[1] = {
            **self.rows[0],
            "api_key_id": "another",
            "num_model_requests": "1",
            "start_time": str(self.start + 60),
            "end_time": str(self.start + 120),
        }
        self.minutes[self.start + 60] = Counter(requests=1, input=4800, output=1000)
        with self.assertRaisesRegex(ValueError, "outside"):
            self.activity(self.rows)

    def test_no_partial_bill_or_zero_net_discount(self):
        for bill in (
            [],
            self.bill[:-1],
            self.bill + [self.bill[0]],
            [
                {**self.bill[0], "amount_value": "0.001"},
                {**self.bill[1], "amount_value": "-0.001"},
                *self.bill[2:],
            ],
        ):
            with self.assertRaises(ValueError):
                self.costs(bill)
        for delta in (
            {"amount_value": "0.000000001"},
            {"amount_value": "-1"},
            {"amount_value": "NaN"},
            {"quantity": "4801"},
            {"quantity_unit": "credits"},
            {"organization_id": "another"},
            {"api_key_id": "other"},
            {"line_item": "another service"},
            {"start_time": "0"},
            {"amount_currency": "aud"},
        ):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                self.costs([{**self.bill[0], **delta}, *self.bill[1:]])

    def test_missing_proof_and_replacement_manifest_preserve_stop(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(settlement, "EVIDENCE", Path(tmp)),
        ):
            with self.assertRaisesRegex(ValueError, "Reconcile the open"):
                preparation_spend.require_reconciled()
            (Path(tmp) / "manifest.json").write_text('{"format": 1}')
            with self.assertRaisesRegex(ValueError, "Changed development"):
                preparation_spend.require_reconciled()

    def test_provider_file_bytes_are_required_each_time(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(settlement, "EVIDENCE", Path(tmp)),
        ):
            name = f"cost_{self.day}_{self.day}.csv"
            path = Path(tmp) / name
            with path.open("w", newline="") as fh:
                wr = csv.DictWriter(fh, fieldnames=list(self.bill[0]))
                wr.writeheader()
                wr.writerows(self.bill)
            hashes = {name: digest(path.read_bytes())}
            self.assertEqual(settlement._export(hashes, self.day, "cost"), self.bill)
            path.write_bytes(path.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "Changed provider"):
                settlement._export(hashes, self.day, "cost")

    def test_no_assumed_hold_release_on_different_amount(self):
        record = {
            "settlement": {
                "preparation_reserved_usd": "0.001302125",
                "legacy_reserved_usd": "0.008229375",
            },
            "outstanding_usd": "0",
        }
        for held in ("0.009531501", "0.009531499", "0.01", "0"):
            with (
                patch.object(
                    preparation_spend, "require_reconciled", return_value=record
                ),
                patch.object(
                    batch,
                    "_prior_exposure",
                    return_value=(Decimal(10), Decimal(held)),
                ),
                self.assertRaisesRegex(ValueError, "current reservations"),
            ):
                batch.current_exposure()

    def test_no_evidence_does_not_mark_the_old_window_as_closed_cleanly(self):
        with self.assertRaisesRegex(ValueError, "Reconcile"):
            preparation_spend.require_reconciled(as_recorded=True)
        raw = preparation_spend.report()
        self.assertEqual(raw["status"], "closed_with_hold")
        self.assertEqual(raw["permitted_new_spend_usd"], "0")

    def test_original_exports_if_present(self):
        if not settlement.EVIDENCE.exists():
            self.skipTest("Full provider evidence is private")
        original = preparation_spend.report()
        current = preparation_spend.require_reconciled()
        self.assertEqual(current["as_recorded"], original)
        self.assertEqual(current["settlement"]["unique_generations"], 664)
        self.assertEqual(current["settlement"]["minutes_checked"], 2880)
        self.assertEqual(current["settlement"]["reservations_accounted_for"], 10)
        self.assertEqual(current["permitted_new_spend_usd"], "0")
        old = batch._prior_exposure()
        self.assertEqual(old[1], Decimal("0.009531500"))
        self.assertEqual(batch.current_exposure(), (old[0], Decimal(0)))
        self.assertEqual(batch.current_exposure(), (old[0], Decimal(0)))
        self.assertEqual(preparation_spend.report(), original)
        from evaluations.financegym_v2 import test_spend

        with (
            patch.object(test_spend, "_merged", return_value=({}, set())),
            self.assertRaisesRegex(ValueError, "cumulative project authority"),
        ):
            test_spend.check_commitment(
                "fixture", Decimal("0.00001"), root=test_spend.RUNS
            )
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            for path in settlement.EVIDENCE.iterdir():
                if path.is_file():
                    (out / path.name).write_bytes(path.read_bytes())
            with patch.object(settlement, "EVIDENCE", out):
                path = out / f"cost_{self.day}_{self.day}.csv"
                path.write_bytes(path.read_bytes() + b" ")
                with self.assertRaisesRegex(ValueError, "Changed provider"):
                    batch.current_exposure()
            self.assertNotIn("api_key_id", json.dumps(current))
