"""Rehearse the diagnostic with hand-authored outputs, real journals and a transport double."""

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from evaluations.financegym_v2 import web_pilot as web
from evaluations.financegym_v2.evaluator import contract_demo as demo
from evaluations.financegym_v2.workflow import first_request
from scripts.sol_baseline import json_bytes
from tests import test_financegym_v2 as fixtures


class WebDiagnosticTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.archive = self.root / "empty-test-ledger.json"
        self.archive.write_bytes(
            json_bytes(
                {
                    "version": 1,
                    "sha256": web.digest(json_bytes({})),
                    "assignments": {},
                    "totals": web.test_spend._summary({}),
                }
            )
        )
        self.addCleanup(patch.stopall)
        task, self.library = demo.case()
        rows = web.pilot.schedule("public-web")
        for row in rows:
            row.update(
                question=task.question,
                cutoff=task.cutoff,
                first_request_sha256=web.digest(
                    json_bytes(first_request(task, row["arm"]))
                ),
            )
        patch.object(web.pilot, "schedule", return_value=rows).start()
        self.plan = web.prepare()
        patch.object(
            web, "ORIGINAL_ENGINE", self.plan["assignments"][0]["registration"]
        ).start()
        self.provider = fixtures.MeteredPilotTests().provider()
        self.factory = Mock(return_value=self.provider)
        self.transport = patch(
            "evaluations.financegym_v2.web_session.PublicGateway"
        ).start()
        self.transport.return_value.health = []
        self.transport.return_value.return_value = self.library
        self.historical = patch.object(
            web,
            "historical",
            return_value={"settled_estimate_usd": "10", "outstanding_usd": "0"},
        ).start()

    def launch(self, registration=None, cap="140", revised=False):
        return web.launch(
            registration or self.plan["registration"],
            Decimal(1),
            Decimal(cap),
            Decimal(4),
            self.factory,
            root=self.root,
            archive=self.archive,
            revised=revised,
        )

    def test_paired_sources_excluded_and_finished_reports_replay_without_network(self):
        self.assertEqual(self.plan, web.prepare())
        self.assertEqual([r["arm"] for r in self.plan["assignments"]], ["team"] * 4)
        self.assertTrue(
            all(r["source_mode"] == "public-web" for r in self.plan["assignments"])
        )
        self.assertEqual(
            web.status(root=self.root, archive=self.archive)["attempted"], 0
        )
        with (
            patch(
                "evaluations.financegym_v2.evidence.local_passages",
                side_effect=AssertionError("Read seeded documents"),
            ),
            patch.object(web, "FINAL_CASE_LIMIT", Decimal(0)),
        ):  # cost warning alone cannot stop the diagnostic
            self.plan = web.prepare()
            summary = self.launch()
            self.assertEqual(summary["released"], 4)
            self.assertEqual(summary["stopped_on"], None)
            self.assertEqual(len(summary["above_final_case_limit"]), 4)
            self.assertTrue(
                all(r["retrieved_editions"] == 1 for r in summary["assignments"])
            )
            self.assertEqual(self.transport.return_value.library, [])
            self.factory.side_effect = AssertionError(
                "Opened a paid provider on replay"
            )
            self.transport.side_effect = AssertionError("Reopened public web on replay")
            self.assertEqual(self.launch(), summary)
            self.assertEqual(web.status(root=self.root, archive=self.archive), summary)

    def test_stops_on_first_withheld_and_leaves_all_enrolled_rows_visible(self):
        self.transport.return_value.return_value = []
        got = self.launch()
        self.assertEqual(got["stopped_on"], self.plan["assignments"][0]["case"])
        self.assertEqual(got["attempted"], 1)
        self.assertEqual(
            [r["state"] for r in got["assignments"]],
            ["withheld", "unattempted", "unattempted", "unattempted"],
        )
        self.factory.side_effect = AssertionError("Tried to continue after diagnosis")
        self.assertEqual(self.launch(), got)
        self.assertEqual(self.factory.call_count, 1)

    def test_billed_writer_failure_preserves_the_count_of_preceding_web_evidence(self):
        original = self.provider.generate

        def refused_draft(payload):
            response = original(payload)
            if payload["text"]["format"]["name"] == "Draft":
                response.body["output"][0]["content"] = [
                    {"type": "refusal", "refusal": "fixture"}
                ]
            return response

        with patch.object(self.provider, "generate", side_effect=refused_draft):
            summary = self.launch()
        first = summary["assignments"][0]
        self.assertEqual(first["state"], "failed")
        self.assertEqual(first["retrieved_editions"], 1)
        self.assertGreater(first["web_search_receipts"], 0)
        self.assertEqual(summary["attempted"], 1)
        self.transport.side_effect = AssertionError(
            "Touched network to recover the source count"
        )
        self.assertEqual(web.status(root=self.root, archive=self.archive), summary)

    def test_funding_and_registration_checked_before_loading_provider(self):
        with self.assertRaisesRegex(ValueError, "registration"):
            self.launch("incorrect")
        with self.assertRaisesRegex(ValueError, "confirmed budget"):
            self.launch(cap="10")
        with (
            patch.object(web.test_spend, "TEST_LIMIT", Decimal("0.99")),
            self.assertRaisesRegex(ValueError, "exceed"),
        ):
            self.launch()
        self.factory.assert_not_called()
        self.transport.assert_not_called()

    def test_revised_registration_has_one_location_and_replays_a_persisted_stop(self):
        with self.assertRaisesRegex(ValueError, "already belongs"):
            self.launch(revised=True)
        with patch.object(web, "ORIGINAL_ENGINE", "0" * 64):
            with self.assertRaisesRegex(ValueError, "Use --revised"):
                self.launch()
            with self.assertRaisesRegex(ValueError, "Incorrect candidate"):
                self.launch("wrong-digest", revised=True)
            self.factory.assert_not_called()
            self.transport.return_value.return_value = []
            first = self.launch(revised=True)
            folder = web.tranche(self.plan, self.root, True)
            self.assertEqual(
                folder.name,
                "web-" + self.plan["assignments"][0]["registration"] + "-pilot",
            )
            self.assertFalse((self.root / "nov26/web-pilot").exists())
            self.factory.side_effect = AssertionError("Rebilled the revised candidate")
            self.assertEqual(
                web.status(root=self.root, archive=self.archive, revised=True), first
            )
            self.assertEqual(self.launch(revised=True), first)
            self.assertEqual(first["attempted"], 1)

    def test_archived_revised_rows_require_original_private_checkpoints(self):
        with patch.object(web, "ORIGINAL_ENGINE", "0" * 64):
            self.transport.return_value.return_value = []
            self.launch(revised=True)
            web.test_spend.seal(self.root, self.archive)
            folder = web.tranche(self.plan, self.root, True)
            folder.rename(self.root / "offline-private-backup")
            with self.assertRaisesRegex(
                ValueError, "Restore archived test checkpoints"
            ):
                web.status(root=self.root, archive=self.archive, revised=True)
            self.factory.side_effect = AssertionError(
                "Rebilled a portable archived charge"
            )
            with self.assertRaisesRegex(
                ValueError, "Restore archived test checkpoints"
            ):
                self.launch(revised=True)

    def test_other_live_tranche_with_the_same_engine_blocks_paid_provider(self):
        self.transport.return_value.return_value = []
        self.launch()
        misplaced = self.root / "nov26/copied-pilot"
        (self.root / "nov26/web-pilot").rename(misplaced)
        self.factory.side_effect = AssertionError(
            "Started paid work for an existing engine"
        )
        with (
            patch.object(web, "ORIGINAL_ENGINE", "0" * 64),
            self.assertRaisesRegex(ValueError, "already has a checkpoint"),
        ):
            self.launch(revised=True)

    def test_pending_last_assignment_checked_before_first_dispatch(self):
        # Seed an interrupted last case through the same registered meter; the first three stay untouched.
        plan = self.plan
        row = plan["assignments"][-1]
        folder = self.root / "nov26/web-pilot"
        folder.mkdir(parents=True)
        web.publish(folder / "registration.json", json_bytes(plan))
        session = web.batch._session(folder, row)
        web._admit(folder, row, session, {})
        self.provider.generate = Mock(side_effect=TimeoutError("uncertain dispatch"))
        with self.assertRaises(TimeoutError):
            web.pilot._run_assignment(
                row, folder / row["case"] / "team", self.provider, session
            )
        with self.assertRaisesRegex(ValueError, "Unconfirmed provider dispatch"):
            self.launch()
        self.factory.assert_not_called()
        self.transport.assert_not_called()
