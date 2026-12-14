"""Exercise the one-case grading adapter using invented enrollment and grading data."""

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from evaluations.financegym_v2 import evaluator
from evaluations.financegym_v2.evaluator import (
    final_web_holdout,
    web_holdout_grade,
)
from evaluations.financegym_v2.evaluator import (
    second_confirmation_grade as grading,
)
from evaluations.financegym_v2.evidence import digest
from scripts.sol_baseline import json_bytes


class SecondConfirmationGradeTest(unittest.TestCase):
    def setUp(self):
        self.directory = (
            Path(self.enterContext(tempfile.TemporaryDirectory())) / "packet"
        )
        self.cases = [
            {
                "id": "invented-one",
                "question": "First test question?",
                "cutoff": "2000-01-01",
            },
            {
                "id": "invented-two",
                "question": "Second test question?",
                "cutoff": "2001-01-01",
            },
        ]
        self.case = self.cases[1]["id"]
        self.ticket = {
            "registration": "a" * 64,
            "case": self.case,
            "question": self.cases[1]["question"],
            "cutoff": self.cases[1]["cutoff"],
        }
        self.runner = Mock()
        self.enroll(self.ticket)
        self.enterContext(
            patch.object(evaluator, "second_confirmation", self.runner, create=True)
        )
        self.accesses = []
        self.sealed_at_read = []
        study = SimpleNamespace(locked=self.locked, digest=digest)
        grader = final_web_holdout.isolated(web_holdout_grade)
        grader.study = study
        self.enterContext(
            patch.object(final_web_holdout, "harness", return_value=(study, grader))
        )

    def enroll(self, ticket, state="withheld", memo=""):
        self.runner.prepare.return_value = {
            "registration": ticket["registration"],
            "assignments": [ticket],
        }
        self.runner.reader_row.return_value = (ticket, state, memo)

    def locked(self, name):
        self.accesses.append(name)
        if name == "questions.json":
            return self.cases
        if name == "grader/rubric.json":
            return {
                self.case: {
                    "items": [{"criterion": "Invented criterion", "page": 1}],
                    "source": {"url": "https://example.invalid/invented"},
                    "direction_options": ["up", "down", "unclear"],
                }
            }
        if name == "grader/outcomes.json":
            self.sealed_at_read.append(
                (self.directory / "operator/signed-grades.json").read_bytes()
            )
            return {self.case: {"verdict": "up"}}
        self.fail("Unexpected fixture access")

    def filled(self, points=0, quote="", direction="unclear"):
        marks = json.loads((self.directory / "reader/sheet.json").read_bytes())
        for group in ("pre", "forward_process"):
            for mark in marks[self.case][group]:
                mark.update(points=points, quote=quote)
        marks[self.case].update(direction=direction, direction_quote=quote)
        return json_bytes(marks)

    def test_withheld_counts_as_one_zero_and_outcome_opens_after_seal(self):
        info = grading.blind(self.directory)
        self.assertEqual(
            info, {"enrolled": 1, "reader": str(self.directory / "reader")}
        )
        self.assertEqual(self.sealed_at_read, [])
        self.assertEqual(
            {p.name for p in (self.directory / "reader").iterdir()},
            {"reports.json", "sheet.json"},
        )
        reports = json.loads((self.directory / "reader/reports.json").read_text())
        self.assertEqual(set(reports), {self.case})
        self.assertEqual(reports[self.case]["memo"], "")
        self.assertEqual(
            set(reports[self.case]),
            {
                "memo",
                "question",
                "cutoff",
                "source",
                "pre",
                "forward_process",
                "directions",
            },
        )
        with self.assertRaisesRegex(ValueError, "supporting report passage"):
            grading.score(self.directory, self.filled(points=1))
        self.assertEqual(self.sealed_at_read, [])
        raw = self.filled()
        score = grading.score(self.directory, raw)
        self.assertEqual(
            score,
            {
                "enrolled": 1,
                "mean": {"pre": 0, "forward_process": 0, "realized": 0},
                "official_score": False,
                "sealed_sha256": digest(raw),
            },
        )
        self.assertEqual(self.sealed_at_read, [raw])
        self.assertEqual(grading.score(self.directory, raw), score)
        with self.assertRaisesRegex(ValueError, "different grade"):
            grading.score(self.directory, raw + b" ")
        self.assertEqual(self.sealed_at_read, [raw, raw])

    def test_qualified_report_requires_support_for_points_and_direction(self):
        memo = "The invented indicator will rise by next week."
        self.enroll(self.ticket, "qualified", memo)
        grading.blind(self.directory)
        with self.assertRaisesRegex(ValueError, "direction lacks evidence"):
            grading.score(self.directory, self.filled(direction="up"))
        self.assertEqual(self.sealed_at_read, [])
        raw = self.filled(1, "will rise", "up")
        self.assertEqual(
            grading.score(self.directory, raw)["mean"],
            {"pre": 1, "forward_process": 1, "realized": 1},
        )
        self.assertEqual(self.sealed_at_read, [raw])

    def test_unsigned_enrollment_nonterminal_and_inconsistent_memos_cannot_open_rubric(
        self,
    ):
        for change in (
            {"case": self.cases[0]["id"]},
            {"question": "Substituted"},
            {"cutoff": "2002-01-01"},
        ):
            with self.subTest(change=change):
                self.enroll(dict(self.ticket, **change))
                with self.assertRaisesRegex(ValueError, "signed enrollment"):
                    grading.blind(self.directory)
        self.enroll(self.ticket)
        for plan in (
            {"registration": "b" * 64, "assignments": [self.ticket]},
            {
                "registration": self.ticket["registration"],
                "assignments": [self.ticket] * 2,
            },
        ):
            self.runner.prepare.return_value = plan
            with self.assertRaisesRegex(ValueError, "signed enrollment"):
                grading.blind(self.directory)
        for state, memo in (
            ("pending", ""),
            ("complete", ""),
            ("qualified", " "),
            ("withheld", " "),
            ("failed", "body"),
        ):
            with self.subTest(state=state):
                self.enroll(self.ticket, state, memo)
                with self.assertRaises(ValueError):
                    grading.blind(self.directory)
        self.enroll(self.ticket)
        self.cases[0]["id"] = self.case
        with self.assertRaisesRegex(ValueError, "signed enrollment"):
            grading.blind(self.directory)
        self.assertEqual(set(self.accesses), {"questions.json"})
        self.assertFalse(self.directory.exists())

    def test_regeneration_and_packet_changes_must_match_before_grading(self):
        self.enroll(self.ticket, "complete", "A synthetic memo.")
        grading.blind(self.directory)
        raw = self.filled()
        with self.assertRaisesRegex(ValueError, "fresh"):
            grading.blind(self.directory)
        other = dict(self.ticket, registration="b" * 64)
        self.enroll(other, "complete", "A synthetic memo.")
        with self.assertRaisesRegex(ValueError, "verified confirmation"):
            grading.score(self.directory, raw)
        self.enroll(self.ticket, "complete", "Changed synthetic memo.")
        with self.assertRaisesRegex(ValueError, "verified confirmation"):
            grading.score(self.directory, raw)
        self.enroll(self.ticket, "complete", "A synthetic memo.")
        for path in (
            "reader/reports.json",
            "reader/sheet.json",
            "operator/" + grading.BINDING,
        ):
            saved = self.directory / path
            original = saved.read_bytes()
            saved.write_bytes(original + b" ")
            with self.subTest(path=path), self.assertRaises(ValueError):
                grading.score(self.directory, raw)
            saved.write_bytes(original)
        self.assertEqual(self.sealed_at_read, [])

    def test_failed_case_and_previous_comparison_cannot_lose_their_grade_seal(self):
        self.enroll(self.ticket, "failed")
        grading.blind(self.directory)
        raw = self.filled()
        summary = grading.score(self.directory, raw)
        self.assertEqual(set(summary["mean"].values()), {0})
        mark = self.directory / "operator/comparison.json"
        saved = json.loads(mark.read_text())
        tampered = deepcopy(saved)
        tampered["sealed_sha256"] = "e" * 64
        mark.write_bytes(json_bytes(tampered))
        with self.assertRaisesRegex(ValueError, "sealed grade"):
            grading.score(self.directory, raw)
        mark.write_bytes(json_bytes(saved))
        (self.directory / "operator/signed-grades.json").unlink()
        with self.assertRaisesRegex(ValueError, "artifact"):
            grading.score(self.directory, raw)
        self.assertEqual(self.sealed_at_read, [raw])


if __name__ == "__main__":
    unittest.main()
