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


class RateDifferences(TestCase):
    def test_subtracting_two_verified_margin_levels_is_a_point_spread(self):
        from evaluations.financegym_v2 import workflow

        p = {
            "P1": {"text": "Operating profit $12 million on sales of $600 million."},
            "P2": {"text": "Adjusted margin reached 27% in the quarter."},
        }
        plan = [
            operation("P1:12", "P1:600", "ratio_percent", "percent"),
            operation("P2:27%", "C1", "subtract", "percent"),
            operation("C1", "P2:27%", "subtract", "%"),
        ]
        values, errors = run(plan, p)
        self.assertFalse(errors)
        self.assertEqual(Decimal(values["C2"]["value"]), 25)
        self.assertEqual(Decimal(values["C3"]["value"]), -25)
        self.assertEqual(values["C1"]["unit"], "percent")
        self.assertEqual(values["C2"]["evidence_ids"], ["P1", "P2"])
        for key in ("C2", "C3"):
            self.assertEqual(values[key]["unit"], "percentage points")
        self.assertEqual(
            workflow.label_bare_calculations("Gap of {{C2}}.", values),
            "Gap of {{C2}} percentage points.",
        )
        self.assertNotIn("percent", workflow.unit_names(values["C2"]["unit"]))

    def test_relative_change_and_a_level_less_points_keep_percent_units(self):
        p = {
            "P1": {
                "text": "The margin was 8 percent after an increase of 2 percentage points."
            },
            "P2": {"text": "The new margin was 10%."},
        }
        vals, errors = run(
            [
                operation("P1:8", "P1:2", "subtract", "percent"),
                operation("P2:10", "P1:8", "change_percent", "percent"),
                operation("P2:10", "P1:8", "subtract", "percent"),
            ],
            p,
        )
        self.assertFalse(errors)
        self.assertEqual(
            [v["unit"] for v in vals.values()],
            ["percent", "percent", "percentage points"],
        )
        self.assertEqual([Decimal(v["value"]) for v in vals.values()], [6, 25, 2])


class PercentDenominator(TestCase):
    def test_qualifier_after_the_rate_must_not_change_its_scope(self):
        for qualifier in (
            " last year",
            " for the prior period",
            " for a rival",
            " of a different division's sales",
            " of prior revenue",
        ):
            with self.subTest(qualifier=qualifier):
                rows, errors = run(
                    [operation("P1:48", "P1:7.5", "divide")],
                    {
                        "P1": {
                            "text": f"Profit was $48 million at a margin of 7.5%{qualifier}."
                        }
                    },
                )
                self.assertFalse(rows)
                self.assertIn("C1", errors)
        for tail in ("7.5% of total sales.", "7.5 percent of net revenue."):
            rows, errors = run(
                [operation("P1:48", "P1:7.5", "divide")],
                {"P1": {"text": "Profit was $48 million, representing " + tail}},
            )
            self.assertFalse(errors)
            self.assertEqual(Decimal(rows["C1"]["value"]), 640)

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

    def test_table_operand_links_include_the_exact_calculation_page(self):
        from evaluations.financegym_v2 import workflow as w

        dated = {"available": "2024-04-03"}
        p = {
            "P1": pdf(self.table, "p. 1") | dated,
            "P2": pdf(self.balance, "p. 3") | dated,
        }
        vals, errors = run(
            [
                operation("P1:22500", "P1:20000"),
                operation("P1:21000", "P1:19100"),
                operation("C1", "C2"),
            ],
            p,
        )
        self.assertFalse(errors)
        claim = w.Claim(
            mode="fact",
            text="The change in sales less incremental costs is {{C3}} million dollars.",
            citations=[
                w.core.Ref(passage="P2", quote="Sales Goods 20,000 22,500 12.5"),
                w.core.Ref(passage="P2", quote="Costs Goods 19,100 21,000 9.9"),
            ],
        )
        task = w.Task("How much did sales less costs change?", "2024-04-04")
        result = w.compile_claim(claim, task, p, vals)
        self.assertEqual(result["pids"], ["P2", "P1"])
        self.assertIn("600 million dollars", result["text"])
        self.assertEqual(len(claim.citations), 2)
        self.assertTrue(
            all(r["quote"] in p[r["passage"]]["text"] for r in result["citations"])
        )
        for patch in (
            {"edition": "other.pdf"},
            {"available": "2024-04-04"},
            {"available": "2024-04-05"},
            {"kind": "wayback"},
            {"text": self.table.replace("millions", "billions")},
            {"text": self.table + " 20,000"},
            {"text": self.table.replace("22,500", "22,501")},
            {"text": self.table.replace("March 2024", "April 2024")},
            {"text": self.table.replace("20,000 22,500", "22,500 20,000")},
        ):
            with (
                self.subTest(patch=patch),
                self.assertRaisesRegex(w.core.CaseError, "both original operands"),
            ):
                w.compile_claim(claim, task, p | {"P1": p["P1"] | patch}, vals)
        with self.assertRaisesRegex(w.core.CaseError, "both original operands"):
            w.compile_claim(
                claim.model_copy(update={"citations": claim.citations[:1]}),
                task,
                p,
                vals,
            )

    def test_only_a_realised_positive_component_can_repair_a_residual(self):
        ops = [
            operation("P1:22500", "P1:20000"),
            {
                **operation("P2:2.0", "P2:0", unit="billion dollars"),
                "metric": "category increase",
            },
            {**operation("C1", "C2"), "metric": "increase outside the category"},
        ]
        for text in (
            "a category largely composed of unwrought gold—contributedthemosttothegrowth,postinga$2.0 billionor 68.8%increase.",
            "The category recorded a $2.0 billion increase.",
        ):
            with self.subTest(text=text):
                values, errors = run(ops, {"P1": pdf(self.table), "P2": pdf(text)})
                self.assertEqual(set(errors), {"C2"})
                self.assertEqual(Decimal(values["C3"]["value"]), 500)
                self.assertEqual(values["C3"]["right"], "P2:2.0")
                self.assertEqual(values["C3"]["evidence_ids"], ["P1", "P2"])
        for text in (
            "There was not a $2.0 billion increase.",
            "The group denied a $2.0 billion increase.",
            "The company did not record a $2.0 billion increase.",
            "The company reported no such gain, never posting a $2.0 billion increase.",
            "It forecast a $2.0 billion increase next year.",
            "It expects to report a $2.0 billion increase.",
            "It could have reported a $2.0 billion increase.",
            "It posted a $2.0 billion increase last year.",
            "It posted a $2.0 billion increase in its guidance.",
        ):
            with self.subTest(text=text):
                values, errors = run(ops, {"P1": pdf(self.table), "P2": pdf(text)})
                self.assertEqual(set(values), {"C1"})
                self.assertEqual(set(errors), {"C2", "C3"})

    def test_bad_rejected_unit_cannot_abort_independent_operations(self):
        ops = [
            operation("P1:22500", "P1:20000"),
            {
                **operation("P2:1.5", "P2:0", unit="percent per share"),
                "metric": "category increase",
            },
            {**operation("C1", "C2"), "metric": "increase outside the category"},
            operation("P1:21000", "P1:19100"),
        ]
        values, errors = run(ops, {"P1": pdf(self.table), "P2": pdf(self.change)})
        self.assertEqual(set(errors), {"C2", "C3"})
        self.assertEqual(set(values), {"C1", "C4"})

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

    def test_verify_residual_from_direct_amount_keep_invalid_operation_rejected(self):
        sources = {"P1": pdf(self.table), "P2": pdf(self.change)}
        ops = [
            operation("P1:22500", "P1:20000"),
            {
                **operation("P2:1.5", "P2:0", unit="billion dollars"),
                "metric": "category increase",
            },
            {**operation("C1", "C2"), "metric": "increase outside the category"},
        ]
        rows, errors = run(ops, sources)
        self.assertEqual(set(errors), {"C2"})
        self.assertNotIn("C2", rows)
        self.assertEqual(rows["C3"]["right"], "P2:1.5")
        self.assertEqual(rows["C3"]["evidence_ids"], ["P1", "P2"])
        self.assertEqual(Decimal(rows["C3"]["value"]), 1000)
        self.assertEqual(calculations.dependencies(["C3"], rows), ["C1", "C3"])
        for attr, value in (
            ("unit", "million dollars"),
            ("right", "P2:1"),
            ("left", "P2:2.5"),
            ("operator", "add"),
        ):
            bad = [ops[0], {**ops[1], attr: value}, ops[2]]
            result, _ = run(bad, sources)
            self.assertNotIn("C3", result)
        for change in ("decrease", "margin", "growth rate", "decline"):
            result, _ = run(
                ops, {**sources, "P2": pdf(self.change.replace("increase", change))}
            )
            self.assertNotIn("C3", result)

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


class DollarScenario(TestCase):
    def setUp(self):
        self.p = {
            "P1": {
                "title": "Example Ltd (EX) Reports Q2 Fiscal 2023 Results",
                "kind": "wayback",
                "text": "Example reaffirms its fiscal 2023 guidance, projecting a revenue range of $1.3 billion to $1.4 billion.",
                "available": "2023-05-01",
                "url": "https://example.org/s",
            },
            "P2": {
                "title": "Example — SEC 10-Q, fiscal 2023 first half revenue, 2022-10-01 to 2023-03-31, accession 0123456789-23-123456",
                "kind": "sec_xbrl",
                "text": "SalesRevenueNet = 710500000 USD; period 2022-10-01 to 2023-03-31. SEC 10-Q filed 2023-04-28.",
                "available": "2023-04-28",
                "url": "https://example.org/q",
            },
        }
        self.first = operation("P1:1.3", "P2:710500000")

    def test_reported_guidance_summary_and_prior_sales_stay_conditional(self):
        url = "https://www.sec.gov/Archives/edgar/data/123/"
        p = {
            "P1": self.p["P1"]
            | {
                "text": "Net loss $33 million. Fiscal 2023 Guidance: Maintained, with revenue projections ranging from $1,300 million to $1,400 million and adjusted EBITDA between $250 million to $280 million."
            },
            "P2": self.p["P2"]
            | {
                "url": url + "current",
                "locator": "Form 10-Q, fiscal 2023 first half revenue, 2022-10-01 to 2023-03-31",
            },
            "P3": {
                "kind": "sec_xbrl",
                "url": url + "annual",
                "locator": "Form 10-K, prior fiscal 2022 full year revenue, 2021-10-01 to 2022-09-30",
                "text": "SalesRevenueNet = 1260000000 USD; period 2021-10-01 to 2022-09-30. SEC 10-K filed 2022-11-18.",
            },
            "P4": {
                "kind": "sec_xbrl",
                "url": url + "prior",
                "locator": "Form 10-Q, prior fiscal 2022 first half revenue, 2021-10-01 to 2022-03-31",
                "text": "SalesRevenueNet = 760000000 USD; period 2021-10-01 to 2022-03-31. SEC 10-Q filed 2022-05-05.",
            },
        }
        ops = [
            operation("P3:1260000000", "P4:760000000"),
            operation("P1:1300", "P2:710500000"),
            operation("P1:1400", "P2:710500000"),
            operation("C2", "C1"),
            operation("C3", "C1", "change_percent", "percent"),
        ]
        vals, errors = run(ops, p)
        self.assertFalse(errors)
        self.assertEqual(
            [Decimal(r["value"]) for r in vals.values()],
            list(map(Decimal, ["500", "589.5", "689.5", "89.5", "37.9"])),
        )
        self.assertEqual(vals["C1"]["unit"], "USD million")
        self.assertNotIn("assumption", vals["C1"])
        self.assertTrue(
            all("assumes" in vals[k]["assumption"] for k in ("C2", "C3", "C4", "C5"))
        )
        for key, attr, old, new in [
            ("P1", "text", "2023", "2022"),
            ("P1", "text", "Net loss", "Canadian net loss"),
            ("P1", "text", "revenue", "segment revenue"),
            ("P1", "text", "Maintained", "Withdrawn"),
            ("P3", "url", "123", "999"),
            ("P2", "url", "123", "321"),
            ("P4", "locator", "first half", "first nine months"),
            ("P4", "text", "USD", "EUR"),
            ("P3", "text", "SalesRevenueNet", "Revenues"),
        ]:
            with self.subTest(key=key, change=new):
                changed = p | {key: p[key] | {attr: p[key][attr].replace(old, new)}}
                self.assertNotIn("C4", run(ops, changed)[0])
        self.assertFalse(run([operation("P1:250", "P2:710500000")], p)[0])

    def test_guide_currency_and_period_qualifiers_after_the_amounts(self):
        for extension in (
            ". All amounts in Singapore dollars.",
            ". All amounts in New Zealand dollars.",
            ". All amounts in Hong Kong dollars.",
            ". Reported in Mexican pesos.",
            " for the European division.",
            " for the first half only.",
            " in the second quarter.",
            " excluding the acquired portfolio.",
        ):
            with self.subTest(extension=extension):
                guide = {
                    **self.p["P1"],
                    "text": self.p["P1"]["text"].rstrip(".") + extension,
                }
                values, errors = run([self.first], {**self.p, "P1": guide})
                self.assertFalse(values)
                self.assertIn("C1", errors)

    def test_explicit_scenario_survives_calculation_chain_and_rendering(self):
        from evaluations.financegym_v2 import workflow as w

        vals, err = run(
            [self.first, operation("P1:1.4", "P2:710500000"), operation("C2", "C1")],
            self.p,
        )
        self.assertFalse(err)
        self.assertEqual(Decimal(vals["C1"]["value"]), Decimal("589.5"))
        for calc in vals.values():
            self.assertIn("assumes", calc["assumption"])
            self.assertEqual(calc["unit"], "million dollars")
        claim = w.Claim(
            text="Reaching the guidance floor would require {{C1}} million dollars in remaining sales.",
            mode="interpretation",
            citations=[
                w.core.Ref(passage=k, quote=p["text"]) for k, p in self.p.items()
            ],
        )
        result = w.compile_claim(
            claim,
            w.Task("What is the implied sales hurdle?", "2023-05-02"),
            self.p,
            vals,
        )
        self.assertIn("same dollar currency", result["text"])

    def test_separate_margin_guidance_preserves_annual_revenue_period(self):
        source = self.p["P1"]
        text = (
            source["text"][:-1]
            + " with a non-GAAP operating margin forecast above 30%."
        )
        values, err = run([self.first], {**self.p, "P1": {**source, "text": text}})
        self.assertFalse(err)
        self.assertIn("assumes", values["C1"]["assumption"])

    def test_filing_suffix_and_trading_name_must_agree(self):
        for legal in (
            "Example, Ltd.",
            "Example Ltd",
            "Example, Inc.",
            "Example Services",
            "Examples",
        ):
            first = self.p["P2"]
            inputs = {
                **self.p,
                "P2": {**first, "title": first["title"].replace("Example", legal)},
            }
            with self.subTest(legal=legal):
                values, errors = run([self.first], inputs)
                self.assertEqual(bool(values), "Ltd" in legal)
                self.assertEqual(bool(errors), "Ltd" not in legal)

    def test_mixed_issuers_currency_period_and_rates_are_rejected(self):
        for k, column, old, new in [
            ("P1", "title", "Example", "Other"),
            ("P1", "text", "Example", "Peer"),
            ("P2", "title", "2023 first half", "2021 first half"),
            ("P2", "text", "USD", "CAD"),
            ("P1", "title", "Q2", "Q3"),
            ("P1", "text", "revenue", "segment revenue"),
            ("P1", "text", "$1.4", "C$1.4"),
            ("P1", "text", "$1.4", "A$1.4"),
            ("P1", "text", "Example", "Canadian currency. Example"),
            ("P1", "kind", "wayback", "unknown"),
            ("P2", "text", "SalesRevenueNet", "Receivables"),
            ("P1", "text", "$1.4 billion", "$1.4 million"),
        ]:
            change = {**self.p[k], column: self.p[k][column].replace(old, new)}
            with self.subTest(change=new):
                self.assertTrue(run([self.first], {**self.p, k: change})[1])


class GoodsLevel(TestCase):
    def test_exclude_changes_and_cross_table_amounts(self):
        from evaluations.financegym_v2.table_claims import balance_level

        header = (
            "March 2022r April 2022 March to April 2022 millions of dollars % change"
        )
        cells = "Balances Goods 123 2,150 ..."
        sample = {
            "text": header
            + " Exports Goods 333 244 5.4 Imports Goods 99 76 3.5 "
            + cells,
            "kind": "publisher_pdf",
            "publisher": "Statistics Canada",
            "edition": "https://www150.statcan.gc.ca/n1/daily-quotidien/220601/dq220601a-eng.pdf",
        }
        self.assertEqual(
            balance_level(sample, "2,150", [header, cells]), "millions of dollars"
        )
        for num, quotes in (
            ("123", [cells]),
            ("5.4", [header, cells]),
            ("-123", [header, cells]),
        ):
            self.assertIsNone(balance_level(sample, num, quotes))
        for new in ("Table2 Imports", "thousands Imports", "Exports"):
            row = {**sample, "text": sample["text"].replace("Imports", new)}
            self.assertIsNone(balance_level(row, "123", [header, cells]))


class CalendarOperand(TestCase):
    def test_date_is_not_a_second_financial_amount(self):
        prefix = "The margin ratio was elevated as of April 28, 2021. "
        text = "Expected savings were $70 million ($28 million excluding payroll)."

        def evaluate(body):
            return run(
                [
                    operation("P1:70", "P1:28"),
                    operation("C1", "P1:70", operator="ratio_percent", unit="percent"),
                ],
                {"P1": {"kind": "wayback", "text": body}},
            )

        rows, errs = evaluate(prefix + text)
        self.assertFalse(errs)
        self.assertEqual(Decimal(rows["C2"]["value"]), Decimal(60))
        for bad in [
            prefix + "Expected savings were $70 million.",
            prefix + text + " Obligations were $28 billion.",
            prefix + text + " Debt rose 28%.",
            "Orders were 28. " + text,
        ]:
            with self.subTest(body=bad):
                self.assertFalse(evaluate(bad)[0])


class PerShareProposal(TestCase):
    @staticmethod
    def prices(price):
        text = f"The cash offer of {price} was higher than the opening bid of $25 per share."
        return run(
            [
                operation("P1:30", "P1:25", unit="dollars per share"),
                operation("C1", "P1:25", "ratio_percent", "percent"),
            ],
            {"P1": {"text": text}},
        )

    def test_equivalent_distributive_basis_preserves_currency_and_percentage(self):
        for phrase in (
            "$30 for each of the remaining shares",
            "$30 for each outstanding share",
            "$30 for each share",
            "$30 for each of the common shares",
        ):
            with self.subTest(phrase=phrase):
                vals, errors = self.prices(phrase)
                self.assertFalse(errors)
                self.assertEqual(Decimal(vals["C1"]["value"]), 5)
                self.assertEqual(Decimal(vals["C2"]["value"]), 20)
                self.assertEqual(vals["C2"]["evidence_ids"], ["P1"])

    def test_no_currency_scale_or_grouping_inferred(self):
        for price in (
            "C$30 for each share",
            "HK$30 for each share",
            "$30 for all the remaining shares",
            "$30 billion for each share",
            "$30 for each group of shares",
            "$30 for each share option",
            "$30 for each share-equivalent",
            "$30 for each of the remaining shareholders",
            "$30 for each two shares",
            "30 for each share",
            "$30 for each share or unit",
            "$30 for each share and $30 in total",
        ):
            with self.subTest(price=price):
                vals, errors = self.prices(price)
                self.assertFalse(vals)
                self.assertEqual(set(errors), {"C1", "C2"})


class RepeatedOperandTests(TestCase):
    def setUp(self):
        from evaluations.financegym_v2 import workflow as w

        self.task = w.Task("What fraction came from maintenance?", "2024-06-11")

        def row(index, text):
            return {
                "title": "Delta Shores earnings results",
                "kind": "wayback",
                "available": "2024-06-10",
                "url": f"https://web.archive.org/web/20240610090909/https://example.org/press/{index}",
                "text": text,
            }

        self.p = {
            "P1": row(1, "Harbor Maintenance added $10 million to the gain."),
            "P2": row(2, "The total gain was $50 million."),
            "P3": row(3, "The Harbor Maintenance team contributed $10 million."),
        }
        self.claim = w.Claim(
            text="Harbor Maintenance added {{P3|$10 million}}, or {{C1}}% of the gain.",
            mode="fact",
            citations=[
                w.core.Ref(passage=k, quote=self.p[k]["text"]) for k in ("P3", "P2")
            ],
        )
        self.vals, errors = run(
            [operation("P1:10", "P2:50", "ratio_percent", "percent")], self.p
        )
        self.assertFalse(errors)

    def test_only_original_operand_is_appended_and_rendered(self):
        from evaluations.financegym_v2 import workflow as w

        result = w.compile_claim(self.claim, self.task, self.p, self.vals)
        self.assertIn("20%", result["text"])
        self.assertEqual(result["pids"], ["P3", "P2", "P1"])
        self.assertEqual(result["citations"][-1]["quote"], self.p["P1"]["text"])
        self.assertEqual(len(self.claim.citations), 2)

    def test_cannot_add_ambiguous_or_mismatched_evidence(self):
        from evaluations.financegym_v2 import workflow as w

        for patch in (
            {"available": "2024-06-12"},
            {"available": "2024-05-06"},
            {"title": "Other Holdings quarterly results"},
            {"text": "Dock Repairs added $10 million to the gain."},
            {"text": "Harbor Maintenance added $10 billion."},
            {
                "text": "Harbor Maintenance added $10 million. Adjustments added $10 million."
            },
            {"text": "Harbor Maintenance cut costs by ($10 million)."},
            {"text": "Harbor Maintenance contributed A$10 million."},
            {"kind": "publisher_pdf"},
        ):
            with (
                self.subTest(patch=patch),
                self.assertRaisesRegex(w.core.CaseError, "both original operands"),
            ):
                w.compile_claim(
                    self.claim,
                    self.task,
                    {**self.p, "P1": {**self.p["P1"], **patch}},
                    self.vals,
                )


class ArchivedStatements(TestCase):
    heading = "Fiscal Quarter Ended June 30, 2024 % of Total Revenues June 30, 2023 % of Total Revenues (In thousands, except share and per share data)"
    first = "Revenues: Company outlets $ 65,042 $ 64,135"
    row = "Franchise royalties and fees 12,203 10,875"

    def statement(self):
        return (
            "Consolidated Statements of Income (Unaudited) "
            + self.heading
            + " "
            + self.first
            + " "
            + self.row
            + " Total revenues 77,245 100.0 % 75,010 100.0 % Cost of sales: Company outlets 34,100 30,504"
        )

    def render(self, body, quotes, suffix="thousand dollars", amount="10,875"):
        from evaluations.financegym_v2 import workflow as w

        task = w.Task("How did royalties change?", "2024-08-01")
        passage = {
            "kind": "wayback",
            "title": "Archived PDF",
            "text": body,
            "url": "https://web.archive.org/web/20240722000000/https://example.org/sales.pdf",
        }
        claim = w.Claim(
            mode="fact",
            text="The earlier figure was {{P1|" + amount + "}} " + suffix + ".",
            citations=[w.core.Ref(passage="P1", quote=s) for s in quotes],
        )
        return w.compile_claim(claim, task, {"P1": passage}, {})

    def test_revenue_and_cost_rows_require_printed_money_witness(self):
        for label, amount in (
            (self.row, "10,875"),
            ("Cost of sales: Company outlets 34,100 30,504", "30,504"),
        ):
            got = self.render(self.statement(), [self.heading, label], amount=amount)
            self.assertIn(amount + " thousand dollars", got["text"])
            self.assertEqual(got["citations"][-1]["quote"], self.first)

    def test_wrong_scale_unlabeled_money_or_ambiguous_row_fail(self):
        from evaluations.financegym_v2 import workflow as w

        for before, after in (
            (" $ ", " "),
            ("thousands", "millions"),
            ("Franchise royalties and fees", "Shares outstanding"),
            ("Income", "Cash Flows"),
            ("12,203", "12,203 %"),
            ("10,875", "10,875 %"),
            ("Franchise royalties and fees", "Unit volume"),
            ("10,875", "10,875 12,456"),
            ("10,875", "(10,875)"),
        ):
            with (
                self.subTest(change=after),
                self.assertRaises((ValueError, w.core.CaseError)),
            ):
                self.render(
                    self.statement().replace(before, after),
                    [s.replace(before, after) for s in [self.heading, self.row]],
                )
        for changes in (
            {"body": self.statement() + " EPS 10,875"},
            {"quotes": [self.row]},
            {"suffix": "thousand Canadian dollars"},
            {"suffix": "thousand euros"},
        ):
            with (
                self.subTest(changes=changes),
                self.assertRaises((ValueError, w.core.CaseError)),
            ):
                self.render(
                    **{
                        "body": self.statement(),
                        "quotes": [self.heading, self.row],
                        **changes,
                    }
                )


class CashAndEquity(TestCase):
    text = "Owners will receive $8.40 in cash and 1.24 ordinary shares of Acorn for each share of Bay stock. It represents a total per share value of $14.00, based on AU$7.60 per share of Acorn."

    def trial(self, s):
        return run(
            [
                operation("P1:14.00", "P1:8.40", unit="$ per share"),
                operation("C1", "P1:14.00", "ratio_percent", "percent"),
            ],
            {"P1": {"text": s}},
        )

    def test_both_legs_attached_to_one_share(self):
        values, errors = self.trial(self.text)
        self.assertFalse(errors)
        self.assertEqual(Decimal(values["C1"]["value"]), Decimal("5.60"))
        self.assertEqual(Decimal(values["C2"]["value"]), 40)

    def test_buyer_currency_and_alternative_terms_cannot_supply_the_cash_leg(self):
        for before, after in [
            ("8.40 in", "8.40 billion in"),
            ("in cash and", "in cash or"),
            ("each share", "each block"),
            ("per share value", "deal value"),
            ("$8.40", "AU$8.40"),
            ("$8.40", "CA$8.40"),
            ("of Acorn for", "of Acorn. Exchange for"),
        ]:
            with self.subTest(change=after):
                vals, errors = self.trial(self.text.replace(before, after))
                self.assertFalse(vals)
                self.assertIn("C1", errors)
