"""Rehearse the GM confirmation and its funding and replay boundaries without live services."""

import json
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from evaluations.financegym_v2 import batch, test_spend, workflow
from evaluations.financegym_v2.evaluator import gm_confirmation as gm
from evaluations.financegym_v2.evaluator import web_holdout_study as original
from scripts.sol_baseline import json_bytes
from tests.test_financegym_v2_web_holdout import InvalidPlan


class GMConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(self.temp) / "test-runs"
        self.root.mkdir()
        self.archive = self.root / "test-charges.json"
        self.archive.write_bytes(
            json_bytes(
                {
                    "version": 1,
                    "assignments": {},
                    "sha256": test_spend._digest({}),
                    "totals": test_spend._summary({}),
                }
            )
        )
        self.original_dir = self.root / "nov26/unseeded-pilot"
        self.second = original.prepare()["assignments"][1]
        self.payer = InvalidPlan()
        self.provider = Mock(return_value=self.payer)
        self.historical = lambda: {"settled_estimate_usd": "10", "outstanding_usd": "0"}
        self.plan = gm.prepare()

    def stop_original(self):
        # The public cost archive retains the exact verified CHIP stop independently of the
        # operator's private folders. Keep subsequent confirmation charges out of this fixture.
        protocol = json.loads(gm.PROTOCOL.read_bytes())
        archive = test_spend._archived(test_spend.ARCHIVE)
        rows = {
            key: archive[key] for key in protocol["verified_prior_non_gm_checkpoints"]
        }
        self.archive.write_bytes(
            json_bytes(
                {
                    "version": 1,
                    "assignments": rows,
                    "sha256": test_spend._digest(rows),
                    "totals": test_spend._summary(rows),
                }
            )
        )

    def launch(self, *, registration=None, authorized="0.25", cap="200", credits="10"):
        return gm.launch(
            registration or self.plan["registration"],
            Decimal(authorized),
            Decimal(cap),
            Decimal(credits),
            self.provider,
            root=self.root,
            archive=self.archive,
            historical=self.historical,
        )

    def test_cli_prepare_uses_only_the_original_gm_question_and_no_grading_content(
        self,
    ):
        read = Path.read_bytes

        def agent_files(path):
            if original.DATA / "grader" in path.parents:
                self.fail("Evaluator-only material entered confirmation preparation")
            return read(path)

        with patch.object(Path, "read_bytes", agent_files):
            self.assertEqual(gm.prepare(), self.plan)
        command = [sys.executable, "-B", "-m", gm.__name__, "prepare"]
        self.assertEqual(
            json.loads(
                subprocess.check_output(
                    command, cwd=Path(__file__).resolve().parents[1]
                )
            ),
            self.plan,
        )
        assignments = self.plan["assignments"]
        self.assertEqual(len(assignments), 1)
        for field in ("case", "arm", "source_mode", "question", "cutoff", "cap_usd"):
            self.assertEqual(assignments[0][field], self.second[field])
        self.assertEqual(self.plan["seeded_editions"], 0)
        self.assertEqual(Decimal(self.plan["maximum_usd"]), Decimal("0.25"))
        self.assertNotEqual(
            self.plan["registration"],
            "e61870ba23c39a00c18c422f060c5b4bfead6e97fcd68b094abccd19fc3937bc",
        )
        self.assertEqual(self.payer.calls, 0)

    def test_original_stop_registration_and_all_funding_gates_precede_provider(self):
        with self.assertRaises(ValueError):
            self.launch()
        self.stop_original()
        for overrides in (
            {"registration": "wrong"},
            {"authorized": "0.24"},
            {"cap": "10"},
            {"credits": "0.24"},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.launch(**overrides)
        with (
            patch.object(test_spend, "TEST_LIMIT", Decimal("0.249")),
            self.assertRaises(ValueError),
        ):
            self.launch()
        self.provider.assert_not_called()

    def test_conflicting_original_private_registration_blocks_confirmation(self):
        self.stop_original()
        self.original_dir.mkdir(parents=True)
        (self.original_dir / "registration.json").write_bytes(
            json_bytes({"registration": "changed"})
        )
        with self.assertRaisesRegex(ValueError, "original stopped study registration"):
            self.launch()
        self.provider.assert_not_called()

    def test_finished_case_is_reported_and_replayed_offline(self):
        self.stop_original()
        read = Path.read_bytes

        def agent_files(path):
            if original.DATA / "grader" in path.parents:
                self.fail("Evaluator-only material entered the paid path")
            return read(path)

        with patch.object(Path, "read_bytes", agent_files):
            initial = gm.status(root=self.root, archive=self.archive)
            self.assertEqual(initial["attempted"], 0)
            self.assertFalse((self.root / "nov26/gm-confirmation-pilot").exists())
            with patch.object(self.payer, "count", wraps=self.payer.count) as count:
                first = self.launch()
        first_request = count.call_args_list[0].args[0]
        self.assertEqual(
            first_request,
            workflow.first_request(
                workflow.Task(self.second["question"], self.second["cutoff"]), "team"
            ),
        )
        self.assertEqual(first["attempted"], 1)
        self.assertEqual(first["released"], 0)
        self.assertEqual(first["assignments"][0]["case"], "gm-ev")
        self.assertEqual(first["assignments"][0]["state"], "failed")
        self.assertGreater(Decimal(first["estimated_cost_usd"]), 0)
        self.assertEqual(self.payer.calls, 2)
        self.provider.side_effect = AssertionError("Duplicate dispatch")
        self.assertEqual(self.launch(), first)
        self.assertEqual(gm.status(root=self.root, archive=self.archive), first)
        self.assertEqual(self.provider.call_count, 1)
        self.assertFalse((self.original_dir / self.second["case"]).exists())

    def test_interrupted_attempt_retains_charge_and_blocks_a_second_admission(self):
        self.stop_original()
        with (
            patch.object(
                self.payer,
                "count",
                side_effect=[100, InterruptedError("fixture stopped before format")],
            ),
            self.assertRaises(InterruptedError),
        ):
            self.launch()
        self.assertEqual(self.payer.calls, 1)
        saved = self.root / "nov26/gm-confirmation-pilot/gm-ev/team/run.json"
        record = json.loads(saved.read_bytes())
        self.assertGreater(Decimal(record["estimated_model_cost_usd"]), 0)
        self.assertEqual(Decimal(record["unreconciled_reservation_usd"]), 0)
        self.provider.reset_mock()
        with self.assertRaises(ValueError):
            self.launch()
        self.provider.assert_not_called()
        self.assertEqual(json.loads(saved.read_bytes())["calls"], record["calls"])

    def test_unconfirmed_generation_stays_reserved_and_never_dispatches_again(self):
        self.stop_original()
        with (
            patch.object(
                self.payer, "generate", side_effect=TimeoutError("mock response lost")
            ),
            self.assertRaises(TimeoutError),
        ):
            self.launch()
        checkpoint = self.root / "nov26/gm-confirmation-pilot/gm-ev/team/run.json"
        before = json.loads(checkpoint.read_bytes())
        self.assertGreater(Decimal(before["unreconciled_reservation_usd"]), 0)
        self.provider.reset_mock()
        with self.assertRaises(ValueError):
            self.launch()
        self.provider.assert_not_called()
        self.assertEqual(
            json.loads(checkpoint.read_bytes())["events"], before["events"]
        )

    def test_lost_private_checkpoint_blocks_rebilling_before_seal(self):
        self.stop_original()
        self.launch()
        (run,) = (self.root / "nov26").glob("*/gm-ev/team/run.json")
        run.parents[2].rename(Path(self.temp) / "detached-gm-confirmation")
        self.provider.reset_mock()
        for action in (
            lambda: gm.status(root=self.root, archive=self.archive),
            self.launch,
        ):
            with self.assertRaises(ValueError):
                action()
        self.provider.assert_not_called()

    def test_other_study_started_the_same_gm_question_under_a_lost_alias(self):
        self.stop_original()
        previous = self.root / "nov26/alternate-pilot"
        previous.mkdir(parents=True)
        alias = {**self.second, "case": "alias"}
        (previous / "registration.json").write_bytes(
            json_bytes({"assignments": [alias]})
        )
        (previous / "started.json").write_bytes(json_bytes({"alias": "f" * 32}))
        self.assertFalse((previous / "alias/team/run.json").exists())
        with self.assertRaises(ValueError):
            self.launch()
        self.provider.assert_not_called()
        self.assertFalse(
            (self.archive.parent / "gm-confirmation-admission.json").exists()
        )

    def test_prior_gm_charges_in_another_tranche_cannot_be_rebilled(self):
        self.stop_original()
        other = self.root / "nov26/historical-renamed-pilot"
        other.mkdir(parents=True)
        ticket = {**self.second, "case": "renamed-case"}
        session = batch._session(other, ticket)
        batch._generate(other, ticket, session, None, InvalidPlan(), None, {})
        with self.assertRaises(ValueError):
            self.launch()
        test_spend.seal(self.root, self.archive)
        other.rename(Path(self.temp) / "offline-prior-gm")
        with self.assertRaises(ValueError):
            self.launch()
        self.provider.assert_not_called()
