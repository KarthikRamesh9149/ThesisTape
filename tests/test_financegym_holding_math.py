"""The question supplies a hypothetical quantity, never a market quote."""

from decimal import Decimal
from unittest import TestCase

from evaluations.financegym_v2 import holding_math as hm
from evaluations.financegym_v2 import workflow as w

QUESTION = "How many Green Power shares would a holder of 3,000 Coast Energy shares receive in the merger and what were those worth at the announcement?"
DAY = "2023-03-12"
TERMS = (
    "Green Power and Coast Energy agreed to an all-stock transaction valued at $2 billion, or $8.21 per share, based on Green’s closing price on March 8, 2023. "
    "Coast shareholders will receive a fixed exchange ratio of 0.105 shares of Green common stock for each share of Coast common stock."
)
SOURCE = {
    "available": "2023-03-10",
    "url": "https://example.org/terms",
    "kind": "sec_current_report",
    "text": TERMS,
}


class HoldingBridge(TestCase):
    def test_conditional_share_count_and_reference_value(self):
        docs = {"P1": SOURCE}
        values = hm.derive(QUESTION, DAY, docs)
        self.assertEqual(Decimal(values["C17"]["value"]), Decimal(315))
        self.assertEqual(Decimal(values["C18"]["value"]), Decimal(24630))
        for key, suffix in [("C17", " Green shares"), ("C18", " dollars")]:
            with self.subTest(key=key):
                part = (
                    "receive "
                    if key == "C17"
                    else "have an approximate reference value of "
                )
                claim = w.Claim(
                    mode="conditional",
                    text="If the holder owns {{Q|3,000}} Coast shares at closing, they would "
                    + part
                    + "{{"
                    + key
                    + "}}"
                    + suffix
                    + ".",
                    citations=[w.core.Ref(passage="P1", quote=values[key]["terms"])],
                )
                t = w.Task(QUESTION, DAY)
                memo = w.compile_claim(claim, t, docs, values)
                self.assertEqual(memo["calculation_ids"], [key])
                self.assertIn("3,000", memo["text"])
                for update in (
                    {"mode": "fact"},
                    {"text": claim.text.replace("3,000", "2,000")},
                    {
                        "citations": [
                            w.core.Ref(
                                passage="P1",
                                quote="Green Power and Coast Energy agreed",
                            )
                        ]
                    },
                ):
                    with self.assertRaises(ValueError):
                        w.compile_claim(
                            claim.model_copy(update=update), t, docs, values
                        )

    def test_ambiguous_or_unavailable_terms_must_fail_closed(self):
        for question in [
            QUESTION.replace("Coast", "Other"),
            QUESTION.replace("Green Power", "Different Group"),
            QUESTION.replace("3,000", "3,001"),
            QUESTION.replace("3,000", "3.2 million"),
            QUESTION + " What about a holder of 500 Coast shares?",
            QUESTION.replace("Coast Energy shares", "Coast Energy preferred shares"),
        ]:
            self.assertFalse(hm.derive(question, DAY, {"P1": SOURCE}))
        for p in (
            {"available": "2023-03-14"},
            {"text": TERMS.replace("fixed", "variable")},
            {"text": TERMS.replace("Coast common", "Other common")},
            {"text": TERMS.replace("will receive", "will not receive")},
            {"text": TERMS + " It was subsequently terminated."},
        ):
            self.assertFalse(hm.derive(QUESTION, DAY, {"P1": {**SOURCE, **p}}))
        other = {**SOURCE, "text": TERMS.replace("0.105", "0.104")}
        self.assertFalse(hm.derive(QUESTION, DAY, {"P1": SOURCE, "P2": other}))
        for text in (
            TERMS.replace("March 8", "March 17"),
            TERMS.replace("per share", "in total"),
            TERMS.replace("Green’s", "Other’s"),
        ):
            self.assertEqual(
                set(hm.derive(QUESTION, DAY, {"P1": {**SOURCE, "text": text}})), {"C17"}
            )
        self.assertEqual(
            set(
                hm.derive(
                    QUESTION,
                    DAY,
                    {
                        "P1": SOURCE,
                        "P2": {**SOURCE, "text": TERMS.replace("8.21", "8.22")},
                    },
                )
            ),
            {"C17"},
        )
