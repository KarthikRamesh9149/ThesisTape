"""A rounded headline and an exact comparison serve different purposes."""

import json
import unittest
from dataclasses import replace
from unittest.mock import patch

from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evaluator import contract_demo, rehearsal

QUOTE = "Quarterly net bookings in Q3 of €2.6 billion"
CONDITION = (
    "If spending recovers, bookings could exceed the reported {{P1|€2.6 billion}}."
)
TABLE = (
    "millions of euros unless otherwise indicated) Q2 2024 Q3 2024 "
    "Total net sales 6,243 7,467 Net bookings2 5,567 2,633 Gross profit 3,212 3,793"
)
PAGE = {
    "url": "https://example.org/results.pdf",
    "publisher": "issuer",
    "available": "2024-10-15",
    "edition": "original",
    "locator": "p. 1",
    "proof": {"locator": "p. 1"},
}


class Comparison(unittest.TestCase):
    def test_rehearsal_exercises_the_extra_reader_without_inserting_answers(self):
        task, library = contract_demo.case()
        pool = [
            replace(library[0], text=f"Source paragraph {i}. " + task.question)
            for i in range(24)
        ]
        result = rehearsal.exercise(task, [task.question], pool)
        self.assertEqual(result["stages"].count("research.supplement"), 1)
        self.assertIn("lead.memo", result["stages"])
        self.assertIn("review.initial", result["stages"])
        self.assertLess(result["writer_passages"], len(pool))

        pack = w.pack_prompt

        def tamper(prompt):
            packed = pack(prompt)
            if packed["text"]["format"]["name"] == "AdditionalEvidence":
                data = json.loads(packed["input"])
                next(iter(data["passages"].values()))["text"] += " altered"
                return {**packed, "input": json.dumps(data)}
            return packed

        with (
            patch.object(w, "pack_prompt", tamper),
            self.assertRaisesRegex(ValueError, "differs from the dated source"),
        ):
            rehearsal.exercise(task, [task.question], pool)

    def test_the_same_comparison_reaches_research_before_followups_and_the_writer(self):
        _, library = contract_demo.case()
        real = w.pack_prompt
        for question, focus in (
            (
                "Will a deal close within the original timetable?",
                "slowest unresolved step",
            ),
            (
                "Will the segment operating margin rise next quarter?",
                "same accounting basis",
            ),
            ("Is a rebound in net bookings likely next quarter?", "rounded headline"),
        ):
            prompts = {}

            def check(prompt, prompts=prompts):
                packed = real(prompt)
                prompts[packed["text"]["format"]["name"]] = json.loads(packed["input"])
                return packed

            pool = [replace(library[0], text=question + " " + library[0].text)]
            with self.subTest(question=question), patch.object(w, "pack_prompt", check):
                rehearsal.exercise(w.Task(question, "2024-11-15"), [question], pool)
                for key in ("Research", "Draft"):
                    self.assertIn(focus, prompts[key]["decision_to_assess"])

    def setUp(self):
        self.rows = {
            "P1": dict(PAGE, text="Q3 2024 results. " + QUOTE + "2"),
            "P3": dict(PAGE, text=TABLE),
        }
        self.task = w.Task("Are quarterly bookings likely to rebound?", "2024-10-16")

    def check(self, text=CONDITION, mode="conditional"):
        claim = w.Claim(
            mode=mode, text=text, citations=[w.core.Ref(passage="P1", quote=QUOTE)]
        )
        return w.compile_claim(claim, self.task, self.rows, {})

    def test_rebound_hurdle_uses_table_precision(self):
        for comparison in (
            "exceed the reported",
            "stay at or below",
            "rise above",
            "be higher than",
        ):
            with (
                self.subTest(comparison=comparison),
                self.assertRaisesRegex(ValueError, "hard forecast threshold"),
            ):
                self.check(CONDITION.replace("exceed the reported", comparison))
        self.check("Bookings were reported at {{P1|€2.6 billion}}.", "fact")
        self.check("If demand improves, bookings could exceed the previous quarter.")
        self.check("If demand improves, bookings could approach {{P1|€2.6 billion}}.")

    def test_no_cross_currency_period_metric_or_edition_inference(self):
        for a, b in (
            ("euros", "dollars"),
            ("Q3 2024", "Q3 2023"),
            ("Q3 2024", "Q4 2024"),
            ("Net bookings2", "Net sales"),
            ("2,633", "2,600"),
            ("2,633", "2,733"),
        ):
            self.rows["P3"] = dict(PAGE, text=TABLE.replace(a, b))
            self.check()
        for key in ("edition", "locator", "publisher", "available"):
            self.rows["P3"] = {**PAGE, "text": TABLE, key: "different"}
            self.check()
        self.rows["P3"] = dict(PAGE, text=TABLE)
        self.rows["P4"] = dict(PAGE, text=TABLE.replace("2,633", "2,644"))
        self.check()

    def test_calculation_units_are_visible_before_the_report_is_reviewed(self):
        values = {
            "C1": {"unit": "billion dollars", "value": "0.70", "evidence_ids": ["P1"]},
            "C2": {"unit": "percent", "value": "116.666667", "evidence_ids": ["P1"]},
        }
        c = w.Claim(
            mode="interpretation",
            text="Expenses fell by {{C1}}, covering {{C2}} of the decline.",
            citations=[w.core.Ref(passage="P1", quote=QUOTE)],
        )
        p = w.compile_claim(c, self.task, self.rows, values)
        self.assertEqual(
            p["text"],
            "Expenses fell by 0.7 billion dollars, covering 116.6667% of the decline.",
        )
        self.assertEqual(p["calculation_ids"], ["C1", "C2"])
        for text in (
            "The reduction was {{C1}} billion dollars.",
            "It covered {{C2}}%.",
            "The {{C1}} billion-dollar reduction covered {{C2}} percent.",
        ):
            self.assertEqual(w.label_bare_calculations(text, values), text)
        values["C1"]["unit"] = "USD billions"
        self.assertEqual(
            w.label_bare_calculations("Cash was {{C1}}.", values),
            "Cash was USD {{C1}} billion.",
        )
        values["C1"]["unit"] = "dollars [untrusted]"
        self.assertEqual(
            w.label_bare_calculations("Cash was {{C1}}.", values), "Cash was {{C1}}."
        )
        with self.assertRaisesRegex(ValueError, "Displayed units"):
            w.compile_claim(
                c.model_copy(update={"text": "Expenses fell by {{C2}} billion yen."}),
                self.task,
                self.rows,
                values,
            )
