import unittest

from evaluations.financegym_v2.workflow import (
    Claim,
    Need,
    Plan,
    Task,
    compile_claim,
    needs_for,
)
from scripts import research_desk_agent as core
from scripts.disney_hulu_case import CaseError


def obligation(anchor, question):
    return Need(
        anchor=anchor,
        question=question,
        search=core.Search(query=question, titles=[], filing_terms=""),
    )


class RecapTests(unittest.TestCase):
    def test_redundant_full_question_does_not_get_an_extra_mandatory_slot(self):
        first = "Why did GDP growth accelerate in the third quarter of 2023"
        second = "what did consumer spending contribute"
        third = "Give a conditional direction for the second estimate"
        q = f"{first}, and {second}? {third}."
        atomic = [
            obligation(first, "What drove the growth acceleration?"),
            obligation(second, "What did stronger consumer spending imply?"),
            obligation(third, "In which direction would the second estimate change?"),
        ]
        summary = obligation(q, "Synthesize the growth drivers and likely revision.")

        def selected(needs):
            return list(
                needs_for(
                    Task(q, "2023-10-27"), Plan(needs=needs, requires_calculation=False)
                ).values()
            )

        self.assertEqual(selected([summary, *atomic]), atomic)
        self.assertEqual(selected([*atomic, summary]), atomic)
        self.assertIn(summary, selected([*atomic[:2], summary]))
        # A global relationship remains assessable when narrower anchors omit it.
        q += " Explain how these factors interact."
        global_need = obligation(q, "Synthesize the interactions across all drivers.")
        self.assertIn(global_need, selected([*atomic, global_need]))
        q = q.replace(
            "Explain how these factors interact.", "Summarize the joint effect."
        )
        global_need = obligation(
            q, "Synthesize the joint effect in a separate summary."
        )
        self.assertIn(
            global_need,
            selected(
                [
                    *atomic,
                    obligation(
                        "Summarize the joint effect", "What is the joint effect?"
                    ),
                    global_need,
                ]
            ),
        )

    def test_period_label_is_bound_to_exact_question_and_cannot_carry_an_amount(self):
        task = Task("What supported output in the third quarter of 2023?", "2023-10-27")
        quote = "Household spending contributed to stronger output."
        p = {
            "P1": {
                "text": quote,
                "url": "https://example.org/release",
                "proof": {"locator": "p. 1"},
                "available": "2023-10-26",
                "title": "Contemporary release",
            }
        }

        def checked(term):
            return compile_claim(
                Claim(
                    mode="fact",
                    text="Spending supported output in {{Q|" + term + "}}.",
                    citations=[core.Ref(passage="P1", quote=quote)],
                ),
                task,
                p,
                {},
            )["text"]

        self.assertEqual(
            checked("the third quarter of 2023"),
            "Spending supported output in the third quarter of 2023.",
        )
        for tampered in [
            "the fourth quarter of 2023",
            "the third quarter of 2024",
            "the third quarter of 2023 at 6%",
        ]:
            with (
                self.subTest(tampered=tampered),
                self.assertRaises((ValueError, CaseError)),
            ):
                checked(tampered)
