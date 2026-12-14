"""V2 output telemetry must never turn a refusal into a charged replacement."""

import json
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from evaluations.financegym_v2 import checkpoint, model_meter
from evaluations.financegym_v2.dispatch_trace import Meter
from evaluations.financegym_v2.workflow import Task
from scripts.disney_hulu_case import CaseError
from scripts.research_team import new_record
from scripts.run_checkpoint import load_receipt, receipt_path
from scripts.sol_provider import Result
from scripts.team_meter import provider_receipt as original_receipt

STAGE = "forecast.analyze"
PROMPT = {"input": "Offline test", "model": model_meter.stage_model(STAGE, "adaptive")}
LIMIT = 900
DETAILS = {"reason": "max_output_tokens"}


class LocalResponse:
    def __init__(self, limited=False):
        self.calls = 0
        self.part = {"type": "output_text", "text": '{"answer":"discard if disputed"}'}
        self.message = {"type": "message", "role": "assistant", "content": [self.part]}
        count = LIMIT if limited else 12
        self.body = {
            "id": "offline-response",
            "status": "incomplete" if limited else "completed",
            "incomplete_details": DETAILS if limited else None,
            "model": PROMPT["model"],
            "service_tier": "default",
            "usage": {
                "input_tokens": 50,
                "input_tokens_details": {"cached_tokens": 0},
                "output_tokens": count,
                "total_tokens": count + 50,
            },
            "output": [self.message],
        }

    def count(self, prompt):
        return 50

    def generate(self, payload):
        self.calls += 1
        return Result(self.body, "offline-request", 0)


class ReceiptEdges(TestCase):
    def start(self, provider):
        folder = Path(self.enterContext(TemporaryDirectory())) / "adaptive"
        task = Task("What changed in the latest report?", "2024-06-01")
        ticket = {
            "arm": "adaptive",
            "question": task.question,
            "cutoff": task.cutoff,
            "case": "offline",
            "cap_usd": "0.50",
            "registration": "fixture",
        }
        record = new_record(
            checkpoint.configuration(ticket, ()), folder, Decimal("0.5")
        )
        meter = Meter(folder, record, provider)

        def resume():
            saved = checkpoint.saved_record(folder, ticket)
            return Meter(folder, saved, provider, continuing=True)

        return task, meter, resume

    def assert_terminal(self, provider, *, crash=False):
        task, meter, resume = self.start(provider)
        if crash:
            with (
                patch.object(meter, "settle", side_effect=OSError("after receipt")),
                self.assertRaises(OSError),
            ):
                meter(STAGE, PROMPT, LIMIT)
            self.assertIn(STAGE, meter.pending)
        else:
            with self.assertRaises(CaseError):
                meter(STAGE, PROMPT, LIMIT)
        paid = model_meter.usage_cost(provider.body, expected_model=PROMPT["model"])
        self.assertGreater(paid, 0)
        restored = resume()
        result, charge, reason = checkpoint.inspect(restored)
        self.assertIsNone(result)
        self.assertIn("without usable output", reason)
        self.assertEqual(charge, paid)
        self.assertEqual(restored.pending, {})
        self.assertEqual(
            restored.record["events"], [["reserve", STAGE], ["settle", STAGE]]
        )
        receipt = load_receipt(receipt_path(restored.directory, STAGE))
        call = restored.record["calls"][STAGE]
        self.assertNotIn("output", receipt)
        self.assertNotIn("output", call)
        self.assertNotIn("discarded", call)
        self.assertNotIn("discard if disputed", json.dumps([receipt, call]))
        self.assertNotIn("private error", json.dumps([receipt, call]))
        disputed = {**call, "discarded": "max_output_tokens"}
        self.assertFalse(model_meter.verified_limit(disputed, receipt))
        with self.assertRaises(CaseError):
            model_meter.recorded_output(call, STAGE, PROMPT, LIMIT)
        failed, _ = checkpoint.finish(restored, checkpoint.failed(task, reason))
        final = resume()
        self.assertEqual(checkpoint.inspect(final), (failed, paid, reason))
        self.assertEqual(checkpoint.replay(final.record, (), failed), failed)
        with self.assertRaises(CaseError):
            final(STAGE, PROMPT, LIMIT)
        self.assertEqual(provider.calls, 1)

    def test_completed_envelope_cannot_override_conflicting_item_or_top_level_status(
        self,
    ):
        for level in ("body", "message", "part"):
            for fields in (
                {"error": {"message": "private error"}},
                {"refusal": "private error"},
                {"incomplete_details": DETAILS},
                {"incomplete_details": {"reason": "limit", "message": "private error"}},
                {"status": "incomplete"},
                {"type": "incomplete"},
                {"status": "failed"},
                {"type": "refusal"},
                {"type": "error"},
            ):
                with self.subTest(level=level, fields=fields):
                    provider = LocalResponse()
                    getattr(provider, level).update(fields)
                    self.assert_terminal(provider)

    def test_explicit_refusal_or_error_beats_top_level_token_limit(self):
        for level in ("body", "message", "part"):
            for fields in (
                {"error": {"message": "private error"}},
                {"refusal": "private error"},
                {"type": "refusal"},
                {"type": "error"},
                {"type": "incomplete"},
                {"status": "failed"},
                {"incomplete_details": {"reason": "content_filter"}},
            ):
                with self.subTest(level=level, fields=fields):
                    provider = LocalResponse(limited=True)
                    getattr(provider, level).update(fields)
                    self.assert_terminal(provider)

    def test_receipt_written_just_before_crash_still_settles_once(self):
        provider = LocalResponse(limited=True)
        provider.message["content"].append(
            {"type": "refusal", "refusal": "private error"}
        )
        self.assert_terminal(provider, crash=True)

    def test_consistent_completion_and_limit_preserve_original_receipt_and_replay(self):
        for limited in (False, True):
            provider = LocalResponse(limited)
            provider.message["status"] = provider.body["status"]
            provider.body["output"].insert(
                0, {"type": "reasoning", "content": None, "status": None}
            )
            _, meter, resume = self.start(provider)
            output = meter(STAGE, PROMPT, LIMIT)
            expected = model_meter.TRUNCATED if limited else provider.part["text"]
            self.assertEqual(output, expected)
            receipt = load_receipt(receipt_path(meter.directory, STAGE))
            call = meter.record["calls"][STAGE]
            self.assertEqual(
                receipt,
                original_receipt(
                    meter.record,
                    STAGE,
                    call,
                    Result(provider.body, "offline-request", 0),
                    False,
                    receipt["received_ms"],
                ),
            )
            restored = resume()
            restored.restore()
            self.assertEqual(restored(STAGE, PROMPT, LIMIT), expected)
            self.assertEqual(provider.calls, 1)
            if not limited:
                for status in ("completed", "incomplete", "failed"):
                    legacy = deepcopy(meter.record)
                    saved = legacy["calls"][STAGE]
                    saved["provider"].update(status=status, incomplete_details=DETAILS)
                    with self.assertRaises(CaseError):
                        model_meter.verify_ledger(legacy, partial=True)
                    with self.assertRaises(CaseError):
                        model_meter.recorded_output(saved, STAGE, PROMPT, LIMIT)
