import json
import shutil
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from evaluations.financegym_v2 import checkpoint
from evaluations.financegym_v2 import test_spend as spend
from evaluations.financegym_v2.workflow import Task
from scripts.research_team import new_record
from scripts.run_checkpoint import own_run, receipt_path
from scripts.sol_baseline import json_bytes
from scripts.sol_provider import MODEL, Result
from scripts.team_meter import Meter


class FakeProvider:
    def __init__(self, response, request):
        self.response = response
        self.request = request

    def count(self, _):
        return 100

    def generate(self, _):
        if self.response is None:
            raise TimeoutError("Simulated unconfirmed dispatch")
        return Result(
            {
                "id": self.response,
                "model": MODEL,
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
            },
            self.request,
            0,
        )


class TestSpendTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "runs"
        self.archive = Path(temp.name) / "audit.json"
        self.archive.write_bytes(
            json_bytes(
                {
                    "version": 1,
                    "assignments": {},
                    "sha256": spend._digest({}),
                    "totals": spend._summary({}),
                }
            )
        )
        self.target = self.root / "nov26" / "transfer-pilot"

    def call(
        self,
        *,
        case="case",
        arm="team",
        tranche="paired",
        response="resp-fixture",
        request="req-fixture",
        finish=True,
    ):
        folder = self.root / tranche / case / arm
        task = Task("What changed?", "2023-02-10")
        ticket = {
            "case": case,
            "arm": arm,
            "cap_usd": "0.25",
            "registration": "fixture",
            "question": task.question,
            "cutoff": task.cutoff,
        }
        record = new_record(
            checkpoint.configuration(ticket, ()), folder, Decimal("0.25")
        )
        meter = Meter(folder, record, FakeProvider(response, request))
        if response is None:
            with self.assertRaises(TimeoutError):
                meter("plan", {"model": MODEL}, 256)
        else:
            meter("plan", {"model": MODEL}, 256)
            if finish:
                checkpoint.finish(meter, checkpoint.failed(task, "Local test case"))
        return folder

    def report(self, **kwargs):
        return spend.report(self.root, self.archive, **kwargs)

    def guard(self, amount="1"):
        return spend.test_budget(
            Decimal(amount), tranche=self.target, root=self.root, archive=self.archive
        )

    def test_exact_cumulative_cap_and_shared_project_writer(self):
        self.call()
        self.assertEqual(
            Decimal(self.report()["settled_estimate_usd"]), Decimal("0.0004")
        )
        with self.guard("3.9996"):
            with (
                self.assertRaisesRegex(ValueError, "Another process"),
                spend.project_guard(self.root),
            ):
                self.fail()
            with (
                self.assertRaisesRegex(ValueError, "Another process"),
                own_run(self.root / "paired"),
            ):
                self.fail()
        for amount in ("3.99960001", "4.0096", "NaN", "-1"):
            with (
                self.subTest(amount=amount),
                self.assertRaises(ValueError),
                self.guard(amount),
            ):
                self.fail()
        with (
            self.assertRaisesRegex(ValueError, "Untracked"),
            spend.test_budget(
                Decimal(1),
                tranche=self.root / "untracked",
                root=self.root,
                archive=self.archive,
            ),
        ):
            self.fail()

    def test_original_pilot_counts_supplementary_charges_and_requires_saved_primary(
        self,
    ):
        self.call()
        self.call(tranche="nov26/transfer-pilot", response="second", request=None)
        with own_run(self.root / "paired"):
            self.assertEqual(
                spend.check_commitment(
                    "paired", Decimal("3.9992"), self.root, self.archive
                ),
                Decimal("0.0004"),
            )
            with self.assertRaisesRegex(ValueError, "USD 4"):
                spend.check_commitment(
                    "paired", Decimal("3.9993"), self.root, self.archive
                )
        spend.seal(self.root, self.archive)
        shutil.rmtree(self.root / "paired")
        with self.assertRaisesRegex(ValueError, "Restore archived"):
            spend.check_commitment("paired", Decimal("1"), self.root, self.archive)

    def test_snapshot_survives_clean_checkout_and_repeated_capture_without_private_ids(
        self,
    ):
        first = self.call()
        before = self.report()
        self.assertEqual(spend.seal(self.root, self.archive), before)
        snapshot = self.archive.read_bytes()
        self.assertNotIn(b"resp-fixture", snapshot)
        self.assertNotIn(b"req-fixture", snapshot)
        shutil.rmtree(self.root)
        self.assertEqual(self.report(require_terminal=True), before)
        self.assertEqual(spend.seal(self.root, self.archive), before)
        self.assertEqual(self.archive.read_bytes(), snapshot)
        later = self.call(
            tranche="nov26/transfer-pilot", response="next-response", request=None
        )
        self.assertEqual(self.report()["calls"], 2)
        self.assertEqual(spend.seal(self.root, self.archive)["calls"], 2)
        shutil.rmtree(later)
        with self.assertRaisesRegex(ValueError, "Restore archived"), self.guard():
            self.fail()
        first.mkdir(parents=True)
        (first / "provider-ids.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "without a checkpoint"):
            self.report()

    def test_pending_dispatch_counts_reservation_and_blocks_paid_or_seal(self):
        self.call(response=None, tranche="nov26/transfer-pilot")
        self.assertEqual(self.report()["calls"], 1)
        self.assertGreater(Decimal(self.report()["outstanding_usd"]), 0)
        original = self.archive.read_bytes()
        for check in (
            lambda: self.report(require_terminal=True),
            lambda: spend.seal(self.root, self.archive),
        ):
            with self.assertRaisesRegex(ValueError, "unfinished|Unfinished"):
                check()
        with self.assertRaisesRegex(ValueError, "reconciled"), self.guard():
            self.fail()
        self.assertEqual(self.archive.read_bytes(), original)

    def test_unfinished_wholly_settled_target_can_resume_but_other_tranche_cannot(self):
        self.call(tranche="nov26/transfer-pilot", finish=False)
        with self.guard():
            pass
        self.call(finish=False, response="different", request="different")
        with self.assertRaisesRegex(ValueError, "reconciled"), self.guard():
            self.fail()

    def test_duplicate_private_ids_detected_across_live_and_archived_assignments(self):
        first = self.call()
        spend.seal(self.root, self.archive)
        shutil.rmtree(first)
        for duplicate in ("response", "request"):
            with self.subTest(duplicate=duplicate):
                second = self.call(
                    case="second",
                    response="resp-fixture"
                    if duplicate == "response"
                    else "another-response",
                    request="req-fixture"
                    if duplicate == "request"
                    else "another-request",
                )
                with self.assertRaisesRegex(ValueError, "Duplicated"):
                    self.report()
                shutil.rmtree(second)

    def test_archived_path_cannot_be_funded_again_using_new_checkpoint_or_private_ids(
        self,
    ):
        first = self.call()
        spend.seal(self.root, self.archive)
        shutil.rmtree(first)
        self.call(response="next-response", request="next-request")
        with self.assertRaisesRegex(ValueError, "Duplicated test path"):
            self.report()

    def test_changed_operator_output_receipt_and_orphans_fail_closed(self):
        folder = self.call()
        path = folder / "run.json"
        record = json.loads(path.read_bytes())
        call = record["calls"]["plan"]
        call["output"] = "edited"
        path.write_bytes(json_bytes(record))
        with self.assertRaisesRegex(ValueError, "private receipt"):
            self.report()
        call["output"] = "{}"
        path.write_bytes(json_bytes(record))
        ids = folder / "provider-ids.json"
        original = ids.read_bytes()
        ids.write_text('{"plan":{"request_id":"req-fixture","response_id":"changed"}}')
        with self.assertRaisesRegex(ValueError, "identity"):
            self.report()
        ids.write_bytes(original)
        file = receipt_path(folder, "plan")
        envelope = json.loads(file.read_bytes())
        envelope["receipt"]["output"] = "changed"
        file.write_bytes(json_bytes(envelope))
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.report()
        (folder / "receipts" / "other.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "Orphaned"):
            self.report()

    def test_modified_archive_and_removed_portable_archive_fail_closed(self):
        self.call()
        spend.seal(self.root, self.archive)
        obj = json.loads(self.archive.read_bytes())
        next(iter(obj["assignments"].values()))["settled"] = "0"
        self.archive.write_bytes(json_bytes(obj))
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.report()
        obj["sha256"] = spend._digest(obj["assignments"])
        self.archive.write_bytes(json_bytes(obj))
        with self.assertRaisesRegex(ValueError, "totals"):
            self.report()
        self.archive.unlink()
        with self.assertRaisesRegex(ValueError, "regular file"):
            self.report()

    def test_history_rejects_changed_record_even_when_cost_is_identical(self):
        folder = self.call()
        spend.seal(self.root, self.archive)
        path = folder / "run.json"
        data = json.loads(path.read_bytes())
        data["elapsed_ms"] += 1
        path.write_bytes(json_bytes(data))
        with self.assertRaisesRegex(ValueError, "differ from current"):
            self.report()
