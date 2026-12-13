"""The signed second-event controller uses original private receipts only in isolated copies."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from evaluations.financegym_v2 import preparation_spend, test_spend
from evaluations.financegym_v2.evaluator import second_confirmation as study
from scripts.run_checkpoint import load
from scripts.sol_baseline import json_bytes
from tests.test_financegym_v2_web_holdout import InvalidPlan


class SignedSecondConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.archive = self.root / "charges.json"
        self.plan = study.prepare()
        self.factory = Mock(return_value=InvalidPlan())

    def install_first_stop(self):
        original = test_spend.RUNS / "nov26" / study.final.RUN_NAME
        if not (original / "started.json").is_file():
            self.skipTest("Original private signed-stop journal unavailable")
        place = self.root / "nov26" / study.final.RUN_NAME
        place.mkdir(parents=True)
        first = next(iter(load(original / "started.json")))
        for name in ("registration.json", "started.json"):
            shutil.copyfile(original / name, place / name)
        shutil.copytree(
            original / first / "team", place / first / "team", dirs_exist_ok=True
        )
        source = place / first / "web-team"
        source.mkdir()
        for key in load(place / first / "team/run.json")["web_receipts"]:
            shutil.copyfile(
                original / first / "web-team" / (key + ".json"),
                source / (key + ".json"),
            )
        # Later genuine confirmation charges can never enter this original baseline fixture.
        keys = load(study.recovery.BASELINE) | study.ADDITIONAL
        stored = test_spend._archived(test_spend.ARCHIVE)
        rows = {k: stored[k] for k in keys}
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
        return place

    def run_one(self, reg=None, usd="0.25", cap="200", credits="1"):
        return study.launch(
            reg or self.plan["registration"],
            Decimal(usd),
            Decimal(cap),
            Decimal(credits),
            self.factory,
            root=self.root,
            archive=self.archive,
            historical=lambda: {"settled_estimate_usd": "10", "outstanding_usd": "0"},
        )

    def test_preparation_checks_signed_files_without_grader_access_or_public_leak(self):
        raw_read = Path.read_bytes

        def guard(p):
            if study.final.DATA / "grader" in p.parents:
                self.fail("Grading material reached generation")
            return raw_read(p)

        with patch.object(Path, "read_bytes", guard):
            enrolled = study.final.harness()[0].prepare()["assignments"]
            (second,) = study.prepare()["assignments"]
            self.assertEqual(
                {k: v for k, v in second.items() if k != "registration"},
                {k: v for k, v in enrolled[1].items() if k != "registration"},
            )
        out = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", "-m", study.__name__, "prepare"]
            )
        )
        self.assertEqual(out["selection_position"], 2)
        self.assertEqual((out["maximum_usd"], out["seeded_editions"]), ("0.25", 0))
        self.assertNotIn(second["case"], str(out))
        self.assertNotIn(second["question"], str(out))

    def test_no_original_or_changed_original_and_funding_fail_before_provider(self):
        with self.assertRaises(ValueError):
            self.run_one()
        place = self.install_first_stop()
        for kwargs in (
            {"reg": "invalid"},
            {"usd": "0.26"},
            {"cap": "13.40"},
            {"credits": "0.24"},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.run_one(**kwargs)
        with (
            patch.object(test_spend, "TEST_LIMIT", Decimal("3.45")),
            self.assertRaises(ValueError),
        ):
            self.run_one()
        (place / "started.json").write_bytes(b"{}")
        with self.assertRaises(ValueError):
            self.run_one()
        self.factory.assert_not_called()

    def test_prior_started_alias_requires_reconciliation(self):
        self.install_first_stop()
        area = self.root / "nov26/alias-pilot"
        area.mkdir()
        (ticket,) = self.plan["assignments"]
        (area / "registration.json").write_bytes(
            json_bytes({"assignments": [{**ticket, "case": "alias"}]})
        )
        (area / "started.json").write_bytes(json_bytes({"alias": "old-admission"}))
        with self.assertRaisesRegex(ValueError, "another admission"):
            self.run_one()
        self.factory.assert_not_called()

    def test_mock_terminal_is_idempotent_and_removing_folder_cannot_rebill(self):
        parent = self.install_first_stop()
        shared = self.root / "common-git"
        shared.mkdir()
        self.enterContext(patch.object(test_spend, "RUNS", self.root))
        self.enterContext(patch.object(test_spend, "ARCHIVE", self.archive))
        # This temporary ledger predates the new research dispatch. The mock
        # tests the signed stop, with its original headroom and no open calls.
        self.enterContext(
            patch.object(preparation_spend, "report", side_effect=preparation_spend.contract)
        )
        # This archived fixture also predates both December comparisons.
        self.enterContext(
            patch(
                "evaluations.financegym_v2.development_spend.report",
                return_value={"settled_estimate_usd": "0", "outstanding_usd": "0"},
            )
        )
        self.enterContext(
            patch.object(study.subprocess, "check_output", return_value=str(shared))
        )
        before = (parent / "started.json").read_bytes()
        raw_read = Path.read_bytes

        def guard(p):
            if study.final.DATA / "grader" in p.parents:
                self.fail("Grading material reached a generation stage")
            return raw_read(p)

        with patch.object(Path, "read_bytes", guard):
            outcome = self.run_one()
        self.assertEqual(outcome["assignments"][0]["state"], "failed")
        self.assertEqual((outcome["enrolled"], outcome["attempted"]), (1, 1))
        self.assertEqual(outcome, self.run_one())
        self.assertEqual(self.factory.call_count, 1)
        shutil.rmtree(self.root / "nov26" / study.RUN_NAME)
        with self.assertRaises(ValueError):
            self.run_one()
        self.assertEqual(self.factory.call_count, 1)
        self.assertEqual(before, (parent / "started.json").read_bytes())
        self.assertEqual(
            (self.root / study.WITNESS).read_bytes(),
            (shared / study.WITNESS).read_bytes(),
        )
        (self.root / study.WITNESS).unlink()
        with self.assertRaises(ValueError):
            self.run_one()
        self.assertEqual(self.factory.call_count, 1)
