"""Verified percent denominators and mixed-scale financial residuals."""

from decimal import Decimal
from unittest import TestCase

from evaluations.financegym_v2 import calculations


def operation(left, right, operator="subtract", unit="million dollars"):
    return {
        "left": left,
        "right": right,
        "operator": operator,
        "unit": unit,
        "metric": "Implied amount",
    }


def run(operations, passages):
    plan = calculations.Plan.model_validate({"operations": operations})
    return calculations.compile_plan(plan.operations, passages, None)


def pdf(text, page="p. 2"):
    return {
        "kind": "publisher_pdf",
        "edition": "example.pdf",
        "locator": page,
        "text": text,
    }


class PercentDenominator(TestCase):
    def test_implied_base_then_annual_residual_preserves_sources_and_precision(self):
        source = {
            "P1": {
                "text": "Half-year profit was $48 million, representing a margin of 7.5%."
            },
            "P2": {"text": "Annual sales outlook is $1.2 billion to $1.4 billion."},
        }
        rows, errors = run(
            [
                operation("P1:$48 million", "P1:7.5%", "divide"),
                operation("P2:1.2", "C1"),
                operation("P2:1.4", "C1"),
            ],
            source,
        )
        self.assertFalse(errors)
        self.assertEqual([Decimal(r["value"]) for r in rows.values()], [640, 560, 760])
        self.assertEqual(rows["C1"]["expression"], "48 ÷ (7.5 ÷ 100)")
        self.assertEqual(rows["C1"]["right"], "P1:7.5")
        self.assertEqual(rows["C2"]["expression"], "(1.2 × 1,000) − C1")
        self.assertEqual(rows["C2"]["evidence_ids"], ["P1", "P2"])
        self.assertEqual(calculations.dependencies(["C3"], rows), ["C1", "C3"])

    def test_only_an_explicit_matching_local_percentage_can_supply_the_base(self):
        for source, rate, output in (
            (
                "Profit $48 million and the prior margin of 7.5%.",
                "7.5",
                "million dollars",
            ),
            (
                "Profit $48 million with a rival margin of 7.5%.",
                "7.5",
                "million dollars",
            ),
            (
                "Profit $48 million while tax was 7.5% of revenue.",
                "7.5",
                "million dollars",
            ),
            ("Profit $48 million at a margin of 7.5%.", "0.075", "million dollars"),
            ("Profit $48 million at a margin of 7.5%.", "7.5", "USD million"),
            ("Profit $48 million at a margin of 7.5%.", "7.5", "million shares"),
            ("Profit was 48 at a margin of 7.5%.", "7.5", "million dollars"),
            ("Profit $48 million at a margin of 0%.", "0", "million dollars"),
            ("Profit $48 million at a margin of 7.5 bps.", "7.5", "million dollars"),
            (
                "Profit $48 million, margin up 7.5 percentage points.",
                "7.5",
                "million dollars",
            ),
            ("Profit $48 million, margin up 7.5% points.", "7.5", "million dollars"),
            (
                "Profit $48 million. The other margin was 7.5%.",
                "7.5",
                "million dollars",
            ),
            (
                "Profit $48 million. Other $48 million, margin of 7.5%.",
                "7.5",
                "million dollars",
            ),
            ("Profit negative $48 million, margin of 7.5%.", "7.5", "million dollars"),
            ("Profit $48 million and sales growth 7.5%.", "7.5", "million dollars"),
        ):
            with self.subTest(text=source, rate=rate, output=output):
                rows, errors = run(
                    [operation("P1:48", "P1:" + rate, "divide", output)],
                    {"P1": {"text": source}},
                )
                self.assertFalse(rows)
                self.assertIn("C1", errors)
        rows, errors = run(
            [operation("P1:48", "P2:7.5", "divide")],
            {"P1": {"text": "Profit $48 million."}, "P2": {"text": "Margin of 7.5%."}},
        )
        self.assertFalse(rows)
        self.assertIn("C1", errors)


class MixedAmounts(TestCase):
    table = (
        "Table 4 Sales, current dollars March 2023r February 2024r March 2024 "
        "February to March 2023 to March 2024 March 2024 millions of dollars % change "
        "Total sales 19,500 20,000 22,500 12.5 15.4 "
        "Total costs 18,000 19,100 21,000 9.9 16.7"
    )
    balance = (
        "Table5 Capital,currentdollars February 2024r March 2024 February to March 2024 "
        "millions of dollars % change Sales Goods 20,000 22,500 12.5 "
        "Costs Goods 19,100 21,000 9.9 Balances Goods 900 1,500 ... r revised"
    )
    change = "The group grew,postinga$1.5 billionor 8.4%increase."

    def test_gross_residual_and_net_change_use_only_published_amounts(self):
        inputs = {
            "P1": pdf(self.table),
            "P2": pdf(self.change, "p. 3"),
            "P3": pdf(self.balance, "p. 4"),
            "P4": pdf("Another series is in millions of dollars.", "p. 3"),
        }
        ops = [
            operation("P1:22500", "P1:20000"),
            operation("C1", "P2:1.5"),
            operation("P1:21000", "P1:19100"),
            operation("P3:1500", "P3:900"),
            operation("C2", "C4", "ratio_percent", "percent"),
            operation("C2", "C3"),
        ]
        rows, errors = run(ops, inputs)
        self.assertFalse(errors)
        self.assertEqual(
            [Decimal(rows[k]["value"]) for k in ("C1", "C2", "C3", "C4", "C6")],
            [2500, 1000, 1900, 600, -900],
        )
        self.assertEqual(rows["C2"]["expression"], "C1 − (1.5 × 1,000)")
        self.assertEqual(rows["C5"]["evidence_ids"], ["P1", "P2", "P3"])
        self.assertEqual(
            Decimal(rows["C5"]["value"]).quantize(Decimal(".1")), Decimal("166.7")
        )

    def test_no_implicit_conversion_operand_or_cross_unit_relabelling(self):
        for text, op in (
            (self.change, operation("P1:1.5", "P1:1,000", "multiply")),
            (self.change, operation("P1:1.5", "P1:1.5", unit="AUD million")),
            (
                self.change.replace("billionor", "billionother"),
                operation("P1:1.5", "P1:1.5"),
            ),
            (self.change.replace("a$", "A$"), operation("P1:1.5", "P1:1.5")),
            (self.table, operation("P1:12.5", "P1:15.4")),
            (self.table, operation("P1:2023", "P1:2024")),
            (self.table.replace("12.5", "12"), operation("P1:22500", "P1:20000")),
            (self.table.replace("19,500", "20,000"), operation("P1:22500", "P1:20000")),
            (
                self.table.replace("current dollars", "constant euros"),
                operation("P1:22500", "P1:20000"),
            ),
            (self.table + " " + self.balance, operation("P1:22500", "P1:20000")),
        ):
            with self.subTest(text=text, operation=op):
                rows, errors = run([op], {"P1": pdf(text)})
                self.assertFalse(rows)
                self.assertIn("C1", errors)
