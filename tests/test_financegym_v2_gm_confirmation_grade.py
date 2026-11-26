import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from evaluations.financegym_v2 import evaluator
from evaluations.financegym_v2.evaluator import gm_confirmation_grade as grade
from scripts.sol_baseline import json_bytes


class GmConfirmationGradeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.packet = self.root / "packet"
        self.archive = self.root / "audit.json"
        gm = next(c for c in grade.study.locked("questions.json") if c["id"] == "gm-ev")
        self.ticket = {
            "case": gm["id"],
            "question": gm["question"],
            "cutoff": gm["cutoff"],
            "arm": "team",
            "registration": "test-registered",
        }
        self.plan = {
            "registration": self.ticket["registration"],
            "assignments": [self.ticket],
        }
        self.runner = Mock()
        self.runner.prepare.return_value = self.plan
        self.runner.reader_row.return_value = (self.ticket, "withheld", "")
        mocked = patch.object(evaluator, "gm_confirmation", self.runner, create=True)
        mocked.start()
        self.addCleanup(mocked.stop)

    def prepare(self):
        return grade.prepare(self.packet, root=self.root, archive=self.archive)

    def score(self, raw):
        return grade.score(self.packet, raw, root=self.root, archive=self.archive)

    def marks(self, credit=0, quote=""):
        sheet = json.loads((self.packet / "reader/sheet.json").read_bytes())
        for category in grade.original.GROUPS:
            for mark in sheet["gm-ev"][category]:
                mark.update(points=credit, quote=quote)
        return json_bytes(sheet)

    def test_withheld_packet_uses_locked_rubric_and_seals_zero_before_outcome(self):
        locked = grade.study.locked

        def reader_only(name):
            self.assertEqual(name, "grader/rubric.json")
            return locked(name)

        with patch.object(grade.study, "locked", side_effect=reader_only):
            self.prepare()
            self.runner.reader_row.assert_called_once_with(
                root=self.root, archive=self.archive
            )
            reports = json.loads((self.packet / "reader/reports.json").read_bytes())
            self.assertEqual(set(reports), {"gm-ev"})
            r = reports["gm-ev"]
            rubric = locked("grader/rubric.json")["gm-ev"]
            self.assertEqual(
                r["pre"],
                [
                    {"criterion": c["criterion"], "page": c["page"]}
                    for c in rubric["items"]
                ],
            )
            self.assertEqual(r["forward_process"], list(grade.original.FORECAST_ITEMS))
            self.assertEqual(r["directions"], rubric["direction_options"])
            self.assertEqual(r["memo"], "")
            with self.assertRaisesRegex(ValueError, "supporting report"):
                self.score(self.marks(1, "Made up quote"))
        self.assertFalse((self.packet / "operator/signed-grades.json").exists())
        raw = self.marks()

        def after_seal(name):
            if name == "grader/outcomes.json":
                self.assertEqual(
                    (self.packet / "operator/signed-grades.json").read_bytes(), raw
                )
            return locked(name)

        with patch.object(grade.study, "locked", side_effect=after_seal):
            result = self.score(raw)
        self.assertEqual(
            result["mean"], {"pre": 0, "forward_process": 0, "realized": 0}
        )
        self.assertFalse(result["official_score"])

    def test_released_text_requires_reader_marks_and_cannot_swap_signed_sheet(self):
        memo = "GM delivered more EVs this quarter."
        self.runner.reader_row.return_value = (self.ticket, "qualified", memo)
        self.prepare()
        with self.assertRaisesRegex(ValueError, "supporting report"):
            self.score((self.packet / "reader/sheet.json").read_bytes())
        raw = self.marks(0.5, memo)
        first = self.score(raw)
        self.assertEqual(first["cases"]["gm-ev"]["pre"], 0.5)
        self.assertEqual(self.score(raw), first)
        with self.assertRaisesRegex(ValueError, "sealed"):
            self.score(self.marks())
        comparison = self.packet / "operator/comparison.json"
        comparison.write_bytes(json_bytes({**first, "cases": {"other-case": {}}}))
        with self.assertRaisesRegex(ValueError, "different sealed study"):
            self.score(raw)

    def test_unstarted_missing_and_nonterminal_results_never_create_packet(self):
        for state, memo in [
            ("not_started", ""),
            ("running", ""),
            ("failed", "unreleased draft"),
            ("complete", ""),
        ]:
            with (
                self.subTest(state=state),
                self.assertRaisesRegex(ValueError, "terminal"),
            ):
                self.runner.reader_row.return_value = (self.ticket, state, memo)
                self.prepare()
            self.assertFalse(self.packet.exists())
        self.runner.reader_row.side_effect = ValueError("No live GM checkpoint")
        with self.assertRaisesRegex(ValueError, "No live"):
            self.prepare()
        self.assertFalse(self.packet.exists())

    def test_changed_registration_state_report_or_foreign_packet_refuses_grading(self):
        self.prepare()
        self.runner.reader_row.return_value = (self.ticket, "failed", "")
        with self.assertRaisesRegex(ValueError, "no longer matches"):
            self.score(self.marks())
        self.runner.reader_row.return_value = (self.ticket, "withheld", "")
        self.runner.prepare.return_value = {**self.plan, "registration": "new"}
        with self.assertRaisesRegex(ValueError, "registration"):
            self.score(self.marks())
        self.runner.prepare.return_value = self.plan
        reports = self.packet / "reader/reports.json"
        old = reports.read_bytes()
        reports.write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "verified GM report"):
            self.score(self.marks())
        reports.write_bytes(old)
        (self.packet / grade.BINDING).unlink()
        with self.assertRaisesRegex(ValueError, "regular file"):
            self.score(self.marks())
        with self.assertRaisesRegex(ValueError, "new GM"):
            self.prepare()
        self.assertFalse((self.packet / "operator/signed-grades.json").exists())
