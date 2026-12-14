"""Regression checks for evidence handoff and independent correction review."""

import json
import unittest
from dataclasses import replace

from evaluations.financegym_v2 import batch_recovery as repair
from evaluations.financegym_v2 import forecast_budget as forecast
from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evidence import Passage


class CorrectionTests(unittest.TestCase):
    def setUp(self):
        self.original = "Described demand was stable."
        self.change = "Order growth accelerated to 4.2%."
        self.context = {"R1": [self.original], "R2": ["Revenue was flat."]}
        self.current = {
            "R1": [self.original, self.original + " " + self.change],
            "R2": ["Unit volume rose as prices fell."],
        }
        self.findings = {"F1": {"owners": ["R1"]}, "F2": {"owners": ["R1", "R2"]}}
        self.options = repair.changed_claims(self.current, self.context, self.findings)

    def decide(self, picks):
        return repair.read_selection(
            json.dumps(
                {
                    "checks": [],
                    "unsupported_claims": [],
                    "missed_question_parts": [],
                    "resolutions": picks,
                }
            ),
            self.options,
        )

    def test_only_new_sentences_are_offered_as_evidence(self):
        self.assertEqual(self.options["F1"], {"R1.2.2": ("R1", self.change)})
        chosen = self.decide({"F1": ["R1.2.2"], "F2": ["R2.1.1"]})
        self.assertEqual(chosen.resolutions[0].witness, self.change)
        self.assertEqual(chosen.resolutions[1].item, "R2")
        self.assertFalse(self.decide({"F1": [], "F2": []}).resolutions)
        for selection in [
            {"F1": ["R1.2.1"], "F2": []},
            {"F1": ["R2.1.1"], "F2": []},
            {"F1": ["R1.1.1"], "F2": []},
            {"F1": []},
            {"F1": [], "F2": [], "F3": []},
            {"F1": [], "F2": "R2.1.1"},
        ]:
            with (
                self.subTest(selection=selection),
                self.assertRaises(w.ModelContractError),
            ):
                self.decide(selection)

    def test_one_owner_per_finding_in_schema_and_replay(self):
        prompt = w.typed_prompt(w.ASTRA_63, "Review", {}, repair.RecoveryReview)
        repair.constrain_review(prompt, self.context, self.findings)
        repair.select_changes(prompt, self.options)
        schema = prompt["text"]["format"]["schema"]["properties"]["resolutions"]
        self.assertEqual(schema["required"], ["F1", "F2"])
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(schema["properties"]["F1"]["items"]["enum"], ["R1.2.2"])
        self.assertEqual(
            [g["items"]["enum"] for g in schema["properties"]["F2"]["anyOf"]],
            [["R1.2.2"], ["R2.1.1"]],
        )
        for invalid in (["R2.1.1", "R1.2.2"], ["R2.1.1", "R2.1.1"]):
            marks = self.decide({"F1": [], "F2": invalid})
            seen = {}
            with self.assertRaises(w.ModelContractError):
                for r in marks.resolutions:
                    repair.note_resolution(self.findings, r, seen)

    def test_no_evidence_for_unchanged_paragraph(self):
        options = repair.changed_claims(self.context, self.context, self.findings)
        self.assertEqual(options, {"F1": {}, "F2": {}})
        p = w.typed_prompt(w.ASTRA_63, "Review", {}, repair.RecoveryReview)
        with self.assertRaises(w.ModelContractError):
            repair.select_changes(p, options)


class CompanionTests(unittest.TestCase):
    def setUp(self):
        self.q = "How did wireless revenue change in Q1 2024? Will net phone additions improve?"
        self.p = Passage(
            "Example Q1 2024",
            "https://example.org/quarter#1",
            "https://example.org/quarter",
            "Example",
            "2024-04-23",
            "sec_current_report",
            "1",
            "Consumer reported 5,000 postpaid phone net losses.",
        )
        self.other = replace(
            self.p,
            locator="2",
            url=self.p.edition + "#2",
            text="Business reported 7,000 postpaid phone net additions in Q1 2024.",
        )

    def test_matching_segment_and_locked_scope(self):
        candidates = [
            replace(self.other, edition="https://example.org/other"),
            replace(self.other, available="2024-06-02"),
            replace(self.other, publisher="Other"),
            replace(self.other, url="http://example.org/quarter"),
            replace(self.other, text=self.other.text.replace("Q1", "Q4")),
            replace(self.other, text=self.other.text.replace("phone", "tablet")),
            replace(self.other, text=self.other.text + " " * 1800),
        ]
        for rows, expected in [
            (candidates, []),
            (candidates + [self.other], [self.other]),
        ]:
            self.assertEqual(
                forecast.comparisons(self.q, {"P1": self.p}, rows, "2024-04-24"),
                expected,
            )
        self.assertFalse(
            forecast.comparisons(
                self.q, {"P1": self.p, "P2": self.other}, [self.other], "2024-04-24"
            )
        )

    def test_keep_price_and_units_together(self):
        q = "What drove the average basket in Q1 2024?"
        row = replace(
            self.other, text="Higher unit prices offset fewer items per transaction."
        )
        self.assertEqual(
            forecast.comparisons(q, {"P1": self.p}, [row], "2024-04-24"), [row]
        )
        self.assertFalse(forecast.companion_rows(q, [self.p], [row], "2024-04-24", 10))

    def test_planner_and_all_forecast_fields_share_a_comparator(self):
        ask = "Will year-over-year revenue growth slow in Q3?"
        q = "What happened to revenue in Q2 2024? " + ask
        guide = forecast.growth_comparison(q)
        task = w.Task(q, "2024-08-09")
        plan = w.first_request(task, "adaptive")
        self.assertIn(guide, plan["instructions"])
        self.assertEqual(json.loads(plan["input"]), task.public())
        self.assertNotIn(guide, w.first_request(task, "team")["instructions"])
        context = {
            "question": q,
            "needs": {"R1": {"anchor": ask}},
            "growth_comparison": guide,
        }
        wrong = "Q3 growth at 4.5% would be a slowdown against the year-earlier 5%."
        correct = (
            "At 4.5% Q3 would exceed Q2 growth of 4%, even below the year-earlier 5%."
        )
        keys = ("base_case", "reversal", "alternative", "R1")
        for text in (wrong, correct):
            issues = {}
            forecast.check_growth_reversal(
                context, {k: [{"text": text}] for k in keys}, issues
            )
            self.assertEqual(set(issues), set(keys) if text == wrong else set())
        self.assertIsNone(
            forecast.growth_comparison(q.replace("slow", "be higher than 5%"))
        )
