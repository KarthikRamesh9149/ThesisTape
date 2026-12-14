"""Signed monthly changes must be observed for the same month in one original release."""

from unittest import TestCase

from evaluations.financegym_v2 import calculations
from evaluations.financegym_v2 import workflow as w

RELEASE = "https://www150.statcan.gc.ca/n1/daily-quotidien/240223/dq240223a-eng.pdf"
HEAD = "Retail trade, December 2023. Retail sales decreased 0.3% to $61.5 billion in December. In volume terms, retail sales increased 0.3% in December."
CORE = (
    "Core retail sales decreased 0.8% in December, led by lower sales at food stores."
)
QUESTION = "What was the gap in Canadian retail sales growth in December 2023?"
END = "2024-02-23"


def publication(text):
    return {
        "kind": "publisher_pdf",
        "publisher": "Statistics Canada",
        "url": RELEASE + "#page=1",
        "edition": RELEASE,
        "text": text,
        "locator": "p. 1",
        "available": END,
    }


class RetailMovement(TestCase):
    def setUp(self):
        self.op = calculations.Plan.model_validate(
            {
                "operations": [
                    {
                        "operator": "subtract",
                        "metric": "Monthly change gap",
                        "unit": "percentage points",
                        "left": "P1:-0.3",
                        "right": "P2:-0.8",
                    }
                ]
            }
        ).operations[0]
        self.docs = {"P1": publication(HEAD), "P2": publication(CORE)}

    def test_verified_direction_preserves_witness_and_formula_order(self):
        v, err = calculations.compile_plan([self.op], self.docs, None)
        self.assertFalse(err)
        self.assertEqual(v["C1"]["value"], "0.5")
        self.assertEqual(v["C1"]["expression"], "(-0.3) − (-0.8)")
        self.assertEqual(v["C1"]["evidence_ids"], ["P1", "P2"])
        claim = w.Claim(
            mode="fact",
            text="Total growth exceeded core growth by {{C1}} percentage points.",
            citations=[
                w.core.Ref(passage=k, quote=p["text"]) for k, p in self.docs.items()
            ],
        )
        checked = w.compile_claim(claim, w.Task(QUESTION, END), self.docs, v)
        self.assertIn("0.5 percentage points", checked["text"])
        self.assertTrue(
            any("decreased 0.8%" in r["quote"] for r in checked["citations"])
        )

    def test_no_inferred_sign_or_unit_from_unrelated_evidence(self):
        for change in [
            {"text": CORE.replace("December", "October")},
            {"text": CORE.replace("decreased", "increased")},
            {"text": "Forecast only, " + CORE},
            {"text": CORE.replace("%", " percentage points")},
            {"text": CORE + " " + CORE},
            {"locator": "p. 2"},
            {"available": "2024-02-24"},
            {"edition": RELEASE.replace("240223", "230223")},
        ]:
            with self.subTest(change=change):
                self.assertIsNone(
                    calculations.retail_spread(
                        self.op, {**self.docs, "P2": {**self.docs["P2"], **change}}
                    )
                )
        for update in [
            {"left": "P1:0.3"},
            {"metric": "Volume gap"},
            {"unit": "percent"},
            {"operator": "add"},
        ]:
            with self.subTest(update=update):
                self.assertIsNone(
                    calculations.retail_spread(
                        self.op.model_copy(update=update), self.docs
                    )
                )

    def test_printed_flow_levels_and_change_columns_never_interchange(self):
        from evaluations.financegym_v2.table_claims import balance_level

        head = "September 2023r October 2023 September to October 2023 millions of dollars % change"
        inputs = ["Exports Goods 123 135 9.8", "Imports Goods 113 115 1.8"]
        page = publication(" ".join([head, *inputs, "Balances Goods 10 20 ..."]))
        for amount in ("123", "135", "113", "115"):
            self.assertEqual(
                balance_level(page, amount, [head, *inputs]), "millions of dollars"
            )
        self.assertEqual(balance_level(page, "1.8", [head, *inputs]), "% change")
        self.assertIsNone(balance_level(page, "123", [head, inputs[1]]))
        self.assertIsNone(balance_level(page, "115", inputs))
        for key, bad in (
            ("text", page["text"].replace("Imports", "Table9 Imports")),
            ("publisher", "Statistics Office"),
        ):
            self.assertIsNone(balance_level({**page, key: bad}, "115", [head, *inputs]))

    def test_scale_in_literal_must_be_printed_with_the_amount(self):
        from evaluations.financegym_v2.operand_units import amount_token

        self.assertEqual(
            amount_token("2.5 billion", "postinga$2.5 billionor 4.4%increase."), "2.5"
        )
        self.assertEqual(
            amount_token("2.5 million", "postinga$2.5 billionor 4.4%increase."),
            "2.5 million",
        )
        self.assertEqual(amount_token("2.5 million", "-$2.5 million"), "2.5 million")
