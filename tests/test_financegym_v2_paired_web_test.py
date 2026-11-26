import json
import shutil
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

from test_financegym_v2_web_holdout import InvalidPlan

from evaluations.financegym_v2 import test_spend
from evaluations.financegym_v2.evaluator import paired_web_test as study
from scripts.disney_hulu_case import CaseError
from scripts.sol_baseline import json_bytes


class MatchedTest(unittest.TestCase):
    def test_four_paid_identities_fail_independently_replay_free_and_cannot_restart(
        self,
    ):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "nov26/paired-transfer-pilot"
            archive = root / "charges.json"
            witness = root / "admission.json"
            archive.write_bytes(
                json_bytes(
                    {
                        "version": 1,
                        "assignments": {},
                        "sha256": test_spend._digest({}),
                        "totals": test_spend._summary({}),
                    }
                )
            )
            provider = InvalidPlan()
            factory = Mock(return_value=provider)
            plan = study.prepare()

            def run(allowed, prior="0"):
                return study.launch(
                    plan["registration"],
                    Decimal(allowed),
                    factory,
                    folder=folder,
                    archive=archive,
                    witness=witness,
                    historical_spend=lambda: {
                        "settled_estimate_usd": prior,
                        "outstanding_usd": "0",
                    },
                )

            with self.assertRaises(ValueError):
                run("0.68")
            with self.assertRaises(ValueError):
                run("0.67", "142.5")
            factory.assert_not_called()
            result = run("0.67")
            self.assertEqual(result["terminal"], 4)
            self.assertEqual(result["campaign"]["assignments"], 4)
            self.assertEqual(result["campaign"]["calls"], provider.calls)
            self.assertGreaterEqual(provider.calls, 4)
            self.assertEqual(result, run("0.67"))
            factory.assert_called_once()
            shutil.rmtree(folder / plan["assignments"][0]["case"])
            with self.assertRaises((ValueError, CaseError)):
                run("0.67")
            factory.assert_called_once()

    def test_reader_has_four_masked_slots_and_seals_before_outcome_access(self):
        from evaluations.financegym_v2.evaluator import paired_web_grade as grade

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "review"
            grader = grade.grading_material(reveal=False)
            enrolled = {
                (t["event"], t["arm"]): "" for t in study.prepare()["assignments"]
            }
            grader.prepare(folder, enrolled)
            reader = (folder / "reader/reports.json").read_bytes()
            reports = json.loads(reader)
            self.assertEqual(len(reports), 4)
            self.assertTrue(all(len(k) == 20 for k in reports))
            self.assertNotIn(b'"arm"', reader)
            sheet = json.loads((folder / "reader/sheet.json").read_bytes())
            for row in sheet.values():
                for group in ("pre", "forward_process"):
                    for mark in row[group]:
                        mark["points"] = 0
            raw = json_bytes(sheet)
            with self.assertRaises(grade.GradesSealed):
                grader.score(folder, raw, enrolled)
            self.assertEqual((folder / "operator/signed-grades.json").read_bytes(), raw)
            first = next(iter(sheet.values()))
            first["pre"][0] = {"points": 1, "quote": "invented text"}
            with self.assertRaisesRegex(ValueError, "evidence"):
                grader.score(folder, json_bytes(sheet), enrolled)
