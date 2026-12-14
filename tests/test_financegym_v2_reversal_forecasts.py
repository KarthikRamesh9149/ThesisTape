"""Separate the requested primary forecast from a specific development that reverses it."""

import unittest
from types import SimpleNamespace as NS
from typing import ClassVar

from evaluations.financegym_v2 import forecasting as f


class ReversalForecasts(unittest.TestCase):
    anchor = "Do you expect Delta Systems’ Q4 revenue growth at constant exchange rates to finish above, level with or below its Q3 rate?"
    trigger_anchor = "Name one development that would change your view."
    needs: ClassVar[dict] = {
        "R1": NS(
            anchor=anchor,
            question="Is Delta Systems’ Q4 2024 revenue growth likely to finish above the Q3 benchmark?",
        ),
        "R2": NS(
            anchor=trigger_anchor,
            question="What development would change the call, and in which direction?",
        ),
    }
    primary = "I expect Q4 constant-currency revenue growth for Delta Systems to finish above the Q3 benchmark of 4.2%."
    reverse = "If reported orders fall markedly in Q4, I would switch from above to below the Q3 benchmark of 4.2% for Delta Systems."
    alternative = (
        "Growth could finish level with the previous quarter if shipments slow."
    )

    def check(self, base=None, reversal=None, outlook=None, alternative=None):
        blocks = {
            "R1": [{"text": t} for t in ([self.primary] if base is None else base)],
            "R2": [
                {"text": t} for t in ([self.reverse] if reversal is None else reversal)
            ],
            "base_case": [{"text": outlook or self.primary}],
            "alternative": [{"text": alternative or self.alternative}],
        }
        return f.diagnostic(
            NS(question=self.anchor + " " + self.trigger_anchor), self.needs, blocks
        )

    def test_base_and_reversal_have_distinct_destinations_and_one_shared_comparator(
        self,
    ):
        self.assertEqual(self.check(), {})
        self.assertEqual(
            self.check(
                reversal=[self.reverse.replace("from above to below", "to below")]
            ),
            {},
        )
        self.assertEqual(
            self.check(outlook="Lean above 4.2% for Delta Systems’ Q4 growth."), {}
        )

    def test_wrong_reversal_is_not_rescued_by_a_correct_primary_call(self):
        for change in (
            ("If reported orders fall markedly", "If conditions change"),
            ("If reported orders fall markedly", "If we monitor the order backlog"),
            ("I would switch", "I would not switch"),
            ("from above to below", "from below to below"),
            ("from above to below", "from below to level with"),
            ("from above to below", "from above to above"),
            ("to below the", "to below or above the"),
            ("in Q4", "in Q1"),
            ("in Q4", "in Q4 2022"),
            (
                "reported orders fall markedly in Q4",
                "reported Q4 revenue falls below its Q3 benchmark",
            ),
            ("the Q3 benchmark", "the Q2 benchmark"),
            ("of 4.2%", "of 8.4%"),
            ("for Delta Systems", "for Pioneer Works"),
            ("for Delta Systems", "for Delta Systems’ operating margin"),
            ("for Delta Systems", "for Pioneer Works versus Delta Systems"),
            ("for Delta Systems", "for Delta Systems at current exchange rates"),
            ("for Delta Systems", "for Q3 revenue growth at Delta Systems"),
        ):
            with self.subTest(change=change):
                self.assertIn(
                    "R2", self.check(reversal=[self.reverse.replace(*change)])
                )
        self.assertIn(
            "R2",
            self.check(
                reversal=[
                    "If Q4 reported demand fell, my view might change.",
                    "I would switch from above to below the Q3 benchmark for Delta Systems.",
                ]
            ),
        )
        self.assertIn(
            "R2",
            self.check(
                reversal=[
                    self.reverse,
                    self.reverse.replace("to below", "to level with"),
                ]
            ),
        )

    def test_evasive_base_competing_calls_scope_and_outlook_fields_are_checked_locally(
        self,
    ):
        for change in (
            ("I expect", "I cannot tell whether"),
            ("to finish above", "to finish above or below"),
            ("Q4", "Q2"),
            ("Q3 benchmark", "Q2 benchmark"),
            ("Delta Systems", "Pioneer Works"),
            ("constant-currency", "current-currency"),
        ):
            with self.subTest(change=change):
                self.assertIn("R1", self.check(base=[self.primary.replace(*change)]))
        self.assertIn("R1", self.check(base=[self.reverse]))
        self.assertIn(
            "R1", self.check(base=["I would monitor quarterly revenue and orders."])
        )
        self.assertIn(
            "R1",
            self.check(base=[self.primary, self.primary.replace("above", "below")]),
        )
        self.assertIn(
            "base_case",
            self.check(
                outlook="The outcome could be above or below the reported quarter."
            ),
        )
        self.assertIn(
            "base_case",
            self.check(
                outlook="I expect Q4 growth for Delta Systems to finish below the Q3 benchmark."
            ),
        )
        self.assertIn("alternative", self.check(alternative=self.primary))
        self.assertIn(
            "base_case",
            self.check(outlook="Lean above 9.2% for Delta Systems’ Q4 growth."),
        )


class SignedAndQualitativeForecasts(unittest.TestCase):
    def test_ranked_sign_belongs_to_the_requested_financial_measure(self):
        target = "Which direction was most likely for comparable store sales?"
        for text, expected in [
            (
                "Global comparable store sales growth is most likely to be negative if visits stay weak.",
                {"lower"},
            ),
            (
                "Positive was the most likely year-over-year direction for comparable store sales.",
                {"higher"},
            ),
            (
                "Margin growth is most likely to be negative while sales face uncertainty.",
                set(),
            ),
            (
                "Analysts gave negative reviews to the sales strategy.",
                set(),
            ),
            ("Global comparable sales growth is not likely to be negative.", set()),
        ]:
            self.assertEqual(f.main_directions(text, target), expected)

    def test_a_paraphrase_cannot_impose_a_numeric_choice_on_an_event_outcome(self):
        task = NS(
            question="Forecast whether the acquisition will close with conditions or be abandoned. Give a development that would change it."
        )
        need = NS(
            anchor="a development that would change it",
            question="What would change your forecast, and in which direction?",
        )
        text = "Switch from abandonment to closing with remedies if the agency endorses a viable divestiture."
        self.assertNotIn(
            "R1", f.diagnostic(task, {"R1": need}, {"R1": [{"text": text}]})
        )
        numeric = NS(question="Forecast the direction of comparable sales growth.")
        need = NS(anchor=numeric.question, question="Which direction is most likely?")
        self.assertIn(
            "R1",
            f.diagnostic(
                numeric,
                {"R1": need},
                {"R1": [{"text": "Management expects challenges."}]},
            ),
        )
