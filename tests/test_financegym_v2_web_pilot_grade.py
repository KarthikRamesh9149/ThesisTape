"""Offline checks for the primary-rubric public-web adapter and its four-row denominator."""

import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evaluations.financegym_v2.evaluator import web_pilot_grade as grade
from scripts.sol_baseline import json_bytes


class WebPilotGradeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dest = self.root / "packet"
        self.plan = grade.web_pilot.prepare()
        self.tickets = self.plan["assignments"]
        (self.root / "registration.json").write_bytes(json_bytes(self.plan))
        states = ["complete", "withheld", "unattempted", "unattempted"]
        self.rows = [
            {
                "case": t["case"],
                "estimated_cost_usd": "0" if state == "unattempted" else "0.15",
                "state": state,
            }
            for t, state in zip(self.tickets, states, strict=True)
        ]
        self.memo = "## Answer\n\nThe contribution came from spending.\n\n## Outlook\n\n**Base case.** A lower reading is likely at the next release.\n"
        self.cohort = (
            self.plan["registration"],
            {
                t["case"]: {
                    "cutoff": t["cutoff"],
                    "question": t["question"],
                    "memo": self.memo if i == 0 else "",
                    "status": row["state"],
                    "cost_usd": row["estimated_cost_usd"],
                }
                for i, (t, row) in enumerate(zip(self.tickets, self.rows, strict=True))
            },
        )

    def test_rejects_missing_duplicate_pending_or_out_of_order_rows(self):
        for states in (
            self.rows[:-1],
            [*self.rows[:3], self.rows[2]],
            [{**self.rows[0], "state": "unattempted"}, *self.rows[1:]],
            [{**self.rows[0], "state": "in_progress"}, *self.rows[1:]],
            [{**self.rows[0], "state": "failed"}, *self.rows[1:]],
        ):
            with (
                self.subTest(states=states),
                patch.object(
                    grade.web_pilot, "_inspection", return_value=(states, None)
                ),
                self.assertRaises(ValueError),
            ):
                grade.assemble(self.root)

    def test_blind_sheet_requires_every_grade_and_seals_before_outcome(self):
        outcome_path = grade.HERE / "outcomes.json"
        seal = self.dest / "operator/signed-grades.json"
        read = Path.read_bytes

        def require_seal(path):
            if path == outcome_path:
                self.assertTrue(
                    seal.exists(),
                    "Opened realized outcomes before the sheet was sealed",
                )
            return read(path)

        with patch.object(Path, "read_bytes", require_seal):
            grade.prepare(self.dest, self.cohort)
            reports = json.loads((self.dest / "reader/reports.json").read_bytes())
            sheet = json.loads((self.dest / "reader/sheet.json").read_bytes())
            for alias, report in reports.items():
                self.assertTrue(re.fullmatch("[0-9a-f]{20}", alias))
                self.assertEqual(set(report), {"question", "cutoff", "memo"})
                for item in [*sheet[alias]["pre"], *sheet[alias]["forecast"].values()]:
                    item["points"] = 0
                sheet[alias]["predicted_direction"] = "undetermined"
            active = next(k for k, v in reports.items() if v["memo"])
            blank = next(k for k, v in reports.items() if not v["memo"])
            sheet[active]["pre"][0].update(
                points=4, witness="The contribution came from spending."
            )
            sheet[active]["forecast"]["direction"].update(
                points=4, witness="A lower reading is likely at the next release."
            )
            sheet[active]["predicted_direction"] = "lower"
            for defect in (
                "missing_row",
                "missing_grade",
                "missing_criterion",
                "invented",
            ):
                broken = json.loads(json_bytes(sheet))
                if defect == "missing_row":
                    del broken[blank]
                elif defect == "missing_grade":
                    broken[blank]["pre"][0]["points"] = None
                elif defect == "missing_criterion":
                    broken[active]["pre"].pop()
                else:
                    broken[blank]["pre"][0].update(points=4, witness="invented fact")
                with self.subTest(defect=defect), self.assertRaises(ValueError):
                    grade.score(self.dest, self.cohort, json_bytes(broken))
                self.assertFalse(seal.exists())
            raw = json_bytes(sheet)
            result = grade.score(self.dest, self.cohort, raw)
            self.assertEqual(result["enrolled"], 4)
            self.assertEqual(result["means"]["pre"], 1 / 12)
            self.assertEqual(result["means"]["forecast_quality"], 1 / 20)
            self.assertEqual(
                sum(
                    r["pre"] + r["post"]
                    for r in result["rows"]
                    if r["status"] != "complete"
                ),
                0,
            )
            self.assertEqual(result["sealed_sha256"], grade.digest(raw))
            self.assertEqual(grade.score(self.dest, self.cohort, raw), result)
            with self.assertRaisesRegex(ValueError, "already sealed"):
                grade.score(self.dest, self.cohort, raw + b"\n")
            with self.assertRaisesRegex(ValueError, "cohort changed"):
                grade.score(self.dest, ("other", self.cohort[1]), raw)
            (self.dest / "reader/sheet.json").write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "reader packet"):
                grade.score(self.dest, self.cohort, raw)
