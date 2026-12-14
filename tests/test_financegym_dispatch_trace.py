"""Exercise the metered Responses transport with local HTTP fixtures only."""

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from http.client import IncompleteRead
from io import BytesIO
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from uuid import UUID

from evaluations.financegym.evidence import portable
from evaluations.financegym_v2 import checkpoint, review_budget, test_spend
from evaluations.financegym_v2.dispatch_trace import Meter, MeteredResponses
from scripts.disney_hulu_case import CaseError
from scripts.research_team import new_record
from scripts.run_checkpoint import load, receipt_path
from scripts.sol_baseline import fingerprint, generation_request, json_bytes
from scripts.sol_provider import LUNA, reservation_cost
from scripts.team_meter import verify_ledger


def response(raw, request_id):
    result = BytesIO(raw)
    result.headers = {"x-request-id": request_id}
    return result


class RequestLookupTests(unittest.TestCase):
    stage = "research.evidence"

    def setUp(self):
        self.prompt = {"model": LUNA, "input": "benign offline fixture"}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "paired" / "example" / "team"
        ticket = {
            "case": "example",
            "arm": "team",
            "cap_usd": "0.32",
            "registration": "fixture",
            "question": "What changed?",
            "cutoff": "2023-05-19",
        }
        record = new_record(
            checkpoint.configuration(ticket, ()), self.folder, Decimal(".32")
        )
        self.client = MeteredResponses("local-test-only")
        self.meter = Meter(self.folder, record, self.client)
        review_budget.protect(self.meter)
        self.sent = []
        self.reply = None
        self.transport = self.enterContext(
            patch("scripts.sol_provider.build_opener")
        ).return_value.open
        self.transport.side_effect = self.open
        self.enterContext(
            patch("evaluations.financegym_v2.dispatch_trace.build_opener")
        ).return_value.open = self.transport

    def lookup(self, stage):
        return self.folder / f"provider-request-{fingerprint(stage.encode())}.json"

    def open(self, request, timeout):
        client_id = request.get_header("X-client-request-id")
        if request.full_url.endswith("/input_tokens"):
            self.assertIsNone(client_id)
            return response(b'{"input_tokens":100}', "req_count")
        self.assertTrue(request.full_url.endswith("/responses"))
        self.assertEqual(UUID(client_id).version, 4)
        payload = json.loads(request.data)
        self.assertEqual(
            payload, generation_request(self.prompt, max_output_tokens=512)
        )
        # Both records must be durable before the simulated network call, even on a crash.
        record = load(self.folder / "run.json")
        entries = [load(p) for p in self.folder.glob("provider-request-*.json")]
        (entry,) = [d for d in entries if d["client_request_id"] == client_id]
        self.assertEqual(entry["checkpoint_id"], record["checkpoint_id"])
        self.assertEqual(entry["request_sha256"], fingerprint(json_bytes(payload)))
        self.assertEqual(
            entry["request_sha256"], record["calls"][entry["stage"]]["request_sha256"]
        )
        self.assertIn(entry["stage"], verify_ledger(record, partial=True)[1])
        self.sent.append(client_id)
        return self.reply(entry["stage"])

    def assert_blocked(self, count=1):
        price = count * reservation_cost(100, 512, LUNA)
        record = load(self.folder / "run.json")
        spent, held = verify_ledger(record, partial=True)
        self.assertEqual((spent, sum(held.values())), (0, price))
        for stage in held:
            self.assertFalse(receipt_path(self.folder, stage).exists())
        self.assertFalse((self.folder / "provider-ids.json").exists())
        (row,) = test_spend.charges(self.root).values()
        self.assertEqual(Decimal(row["held"]), price)
        again = Meter(self.folder, record, self.client, continuing=True)
        before = self.transport.call_count
        with self.assertRaisesRegex(CaseError, "Reconcile saved"):
            again("lead.memo", self.prompt, 512)
        with self.assertRaisesRegex(CaseError, "Unconfirmed provider dispatch"):
            checkpoint.restore(again)
        with self.assertRaisesRegex(CaseError, "Reconcile saved"):
            again("lead.memo", self.prompt, 512)
        self.assertEqual(self.transport.call_count, before)
        self.assertEqual(len(self.sent), count)

    def test_unmetered_generation_refused_before_transport(self):
        with self.assertRaisesRegex(CaseError, "requires a metered assignment"):
            self.client.generate(self.prompt)
        self.transport.assert_not_called()

    def test_rejection_keeps_private_lookup_and_full_hold_after_restart(self):
        def reject(_):
            raise HTTPError(
                "https://example.invalid",
                400,
                "invalid",
                {
                    "X-Request-ID": "req_private_fixture",
                    "Authorization": "private-header",
                },
                BytesIO(
                    b'{"error":{"code":"invalid_prompt","param":"req_private_fixture","message":"private body"}}'
                ),
            )

        self.reply = reject
        with self.assertRaisesRegex(CaseError, "HTTP 400 .*invalid_prompt") as raised:
            self.meter(self.stage, self.prompt, 512)
        self.assert_blocked()
        self.assertEqual(self.transport.call_count, 2)
        lookup = self.lookup(self.stage)
        trace = load(lookup)
        self.assertEqual(trace["http_status"], 400)
        self.assertEqual(trace["request_id"], "req_private_fixture")
        self.assertEqual(trace["client_request_id"], self.sent[0])
        self.assertFalse(lookup.stat().st_mode & 0o077)
        for secret in (
            "benign offline fixture",
            "private-header",
            "private body",
            "local-test-only",
            "req_count",
        ):
            self.assertNotIn(secret, lookup.read_text())
            self.assertNotIn(secret, str(raised.exception))
        shared = b"".join(portable(self.folder).values())
        for identity in ("req_private_fixture", self.sent[0]):
            self.assertNotIn(identity, str(raised.exception))
            self.assertNotIn(identity.encode(), shared)

    def test_timeout_preserves_client_id_without_inventing_a_response(self):
        def timeout(_):
            raise TimeoutError

        self.reply = timeout
        with self.assertRaisesRegex(CaseError, "did not return a confirmed"):
            self.meter(self.stage, self.prompt, 512)
        self.assert_blocked()
        trace = load(self.lookup(self.stage))
        self.assertEqual(self.sent, [trace["client_request_id"]])
        self.assertNotIn("request_id", trace)
        self.assertNotIn("http_status", trace)
        with self.assertRaisesRegex(CaseError, "requires a metered assignment"):
            self.client.generate(self.prompt)
        self.assertEqual(self.transport.call_count, 2)

    def test_unreadable_response_preserves_only_a_safe_header(self):
        self.reply = lambda _: response(b"not json", "req_partial")
        with self.assertRaisesRegex(CaseError, "invalid JSON"):
            self.meter(self.stage, self.prompt, 512)
        self.assert_blocked()
        self.assertEqual(load(self.lookup(self.stage))["request_id"], "req_partial")

    def test_invalid_request_header_does_not_get_saved(self):
        self.reply = lambda _: response(b"[]", "req_leak\nextra")
        with self.assertRaisesRegex(CaseError, "unexpected response"):
            self.meter(self.stage, self.prompt, 512)
        self.assert_blocked()
        self.assertNotIn("request_id", load(self.lookup(self.stage)))

    def test_interrupted_trace_write_cannot_send_generation(self):
        with (
            patch(
                "evaluations.financegym_v2.dispatch_trace.publish",
                side_effect=OSError("full"),
            ),
            self.assertRaisesRegex(OSError, "full"),
        ):
            self.meter(self.stage, self.prompt, 512)
        self.assertEqual(self.transport.call_count, 1)
        self.assertFalse(self.sent)
        self.assertTrue(self.meter.pending)

    def test_connection_drops_after_headers_before_body_completes(self):
        def interrupted(_):
            stream = response(b"", "req_interrupted")
            stream.read = Mock(side_effect=IncompleteRead(b"private fragment"))
            return stream

        self.reply = interrupted
        with self.assertRaisesRegex(CaseError, "did not return a confirmed"):
            self.meter(self.stage, self.prompt, 512)
        self.assert_blocked()
        self.assertEqual(load(self.lookup(self.stage))["request_id"], "req_interrupted")

    def test_stale_trace_is_not_replaced_or_reused(self):
        lookup = self.lookup(self.stage)
        lookup.write_bytes(b"prior lookup")
        with self.assertRaisesRegex(CaseError, "Duplicate or mismatched"):
            self.meter(self.stage, self.prompt, 512)
        self.assertEqual(lookup.read_bytes(), b"prior lookup")
        self.assertFalse(self.sent)

    def test_shared_transport_never_crosses_parallel_request_ids(self):
        barrier = Barrier(2)

        def rejected(stage):
            barrier.wait(timeout=5)
            raise HTTPError(
                "https://example.invalid",
                429,
                "limited",
                {"x-request-id": f"req_{stage}"},
                BytesIO(b"{}"),
            )

        self.reply = rejected
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [
                pool.submit(self.meter, stage, self.prompt, 512)
                for stage in ("left", "right")
            ]
            for job in jobs:
                with self.assertRaisesRegex(CaseError, "HTTP 429"):
                    job.result(timeout=10)
        self.assert_blocked(2)
        self.assertEqual(len(set(self.sent)), 2)
        for stage in ("left", "right"):
            self.assertEqual(load(self.lookup(stage))["request_id"], f"req_{stage}")

    def successful_reply(self):
        body = {
            "model": LUNA,
            "id": "resp_example",
            "status": "completed",
            "service_tier": "default",
            "usage": {
                "input_tokens": 100,
                "input_tokens_details": {},
                "output_tokens": 20,
            },
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "{}"}],
                }
            ],
        }
        self.reply = lambda _: response(json_bytes(body), "req_example")

    def test_interruption_after_receipt_recovers_once_without_new_dispatch(self):
        self.successful_reply()
        with (
            patch.object(self.meter, "settle", side_effect=OSError("interrupted")),
            self.assertRaisesRegex(OSError, "interrupted"),
        ):
            self.meter(self.stage, self.prompt, 512)
        self.assertTrue(receipt_path(self.folder, self.stage).exists())
        saved = load(self.folder / "run.json")
        restored = Meter(self.folder, saved, self.client, continuing=True)
        self.assertEqual(restored.restore(), [self.stage])
        self.assertEqual(restored.restore(), [])
        self.assertEqual(restored(self.stage, self.prompt, 512), "{}")
        self.assertEqual(verify_ledger(saved), (Decimal(".00002"), {}))
        self.assertEqual(self.transport.call_count, 2)

    def test_success_still_settles_once_and_replays_without_another_http_request(self):
        self.successful_reply()
        self.assertEqual(self.meter(self.stage, self.prompt, 512), "{}")
        record = load(self.folder / "run.json")
        again = Meter(self.folder, record, self.client, continuing=True)
        again.restore()
        self.assertEqual(again(self.stage, self.prompt, 512), "{}")
        self.assertEqual(self.transport.call_count, 2)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(verify_ledger(record), (Decimal(".00002"), {}))
        self.assertEqual(again.ids[self.stage]["request_id"], "req_example")
        self.assertNotIn(
            self.sent[0].encode(), b"".join(portable(self.folder).values())
        )
