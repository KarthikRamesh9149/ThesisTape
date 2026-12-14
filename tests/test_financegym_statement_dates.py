"""Check the amount, sign, calendar period and column of a statement together."""

from decimal import Decimal
from unittest import TestCase

from evaluations.financegym_v2 import calculations, issuer_events
from evaluations.financegym_v2 import question_horizon as horizon
from evaluations.financegym_v2 import workflow as w

BASIS = "Consolidated Statements of Operations (In thousands, except per share data; unaudited)"
HEAD = BASIS + " | Three Months Ended June 30, | 2022 2021 | Revenue $ 81,567 $ 77,102"
TEXT = (
    HEAD + " | Operating income (loss) 1,048 (2,091) | Earnings per share 0.12 (0.07)"
)
DOC = {
    "P1": {
        "available": "2022-08-02",
        "text": TEXT,
        "kind": "sec_current_report",
        "locator": "EX-99.1 statement · 0000000001-22-000001",
        "url": "https://www.sec.gov/Archives/edgar/data/1/123/q.htm",
    }
}
ASK = "How did second-quarter 2022 revenue affect the operating margin?"


class StatementDates(TestCase):
    def test_recovered_loss_is_signed_and_units_are_local(self):
        ops = calculations.Plan.model_validate(
            {
                "operations": [
                    {
                        "operator": "subtract",
                        "metric": "operating change",
                        "unit": "thousand dollars",
                        "left": "P1:1,048",
                        "right": "P1:-2091",
                    }
                ]
            }
        ).operations
        values, errors = calculations.compile_plan(ops, DOC, None)
        self.assertFalse(errors)
        self.assertEqual(values["C1"]["right"], "P1:(2,091)")
        self.assertEqual(Decimal(values["C1"]["value"]), Decimal(3139))
        for v in ["2,091", "-0.07", "-1,048"]:
            self.assertFalse(
                calculations.compile_plan(
                    [ops[0].model_copy(update={"right": "P1:" + v})], DOC, None
                )[0]
            )
        for altered in [
            TEXT.replace("; unaudited", "; except revenue"),
            TEXT.replace("thousands", "unknown"),
        ]:
            self.assertIsNone(
                issuer_events.statement_basis({**DOC["P1"], "text": altered}, "81,567")
            )

    def test_aligned_column_only(self):
        first = "For {{Q|Q2 2021}}, sales were {{P1|77,102}} thousand dollars."

        def bind(text, q=ASK, quote=HEAD):
            return horizon.statement_quarters(
                text, q, {"P1": [quote]}, DOC, w.adjacent_units
            )

        self.assertIn("Three Months Ended June 30", bind(first))
        for altered in [
            first.replace("2021", "2020"),
            first.replace("Q2", "Q3"),
            first.replace("77,102", "81,567"),
            first.replace("}},", "}}%,"),
            first.replace("For ", "For fiscal "),
        ]:
            self.assertEqual(bind(altered), altered)
        self.assertEqual(first, bind(first, q=ASK.replace("2022", "fiscal 2022")))
        self.assertEqual(first, bind(first, quote="Revenue $ 81,567 $ 77,102"))
        claim = w.Claim(
            text=first, citations=[w.core.Ref(passage="P1", quote=HEAD)], mode="fact"
        )
        checked = w.compile_claim(claim, w.Task(ASK, "2022-08-03"), DOC, {})
        self.assertIn("June 30, 2021", checked["text"])

    def test_exact_requested_ordinal_and_comparative_date(self):
        def bind(text):
            return horizon.statement_quarters(
                text, ASK, {"P1": [HEAD]}, DOC, w.adjacent_units
            )

        text = "For the three months ended June 30, {{P1|2022}} versus {{P1|2021}}"
        self.assertIn("{{P1|June 30}}", bind(text))
        for other in (
            text.replace("June", "April"),
            text.replace("2022", "2020"),
            text.replace("P1", "P2"),
        ):
            self.assertEqual(bind(other), other)
        self.assertEqual(bind("In {{Q|Q2 2022}}"), "In {{Q|second-quarter 2022}}")
        self.assertEqual(bind("In {{Q|Q4 2022}}"), "In {{Q|Q4 2022}}")
