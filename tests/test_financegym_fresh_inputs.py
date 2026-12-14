"""A shortened question, missing quarter pair, or weak outlook must not silently erase a task."""

import unittest
from dataclasses import replace

from evaluations.financegym_v2 import evidence, forecasting
from evaluations.financegym_v2 import workflow as w

DAY = "2023-08-25"


class ForecastInputs(unittest.TestCase):
    def test_hyphen_in_number_free_quarter_does_not_change_period(self):
        q = "How does Acorn's reported third-quarter loss compare to expectations?"
        src = {
            "P1": {
                "text": "Acorn posted a loss after the takeover.",
                "locator": "page",
                "url": "https://example.org/file",
                "edition": "https://example.org/file",
                "available": DAY,
            }
        }

        def check(period):
            claim = w.Claim(
                mode="fact",
                text="Acorn posted a loss in the {{Q|" + period + "}}.",
                citations=[{"passage": "P1", "quote": src["P1"]["text"]}],
            )
            return w.compile_claim(claim, w.Task(q, DAY), src, {})["text"]

        self.assertIn("third quarter", check("third quarter"))
        for other in ("second quarter", "third fiscal quarter", "third quarter 2023"):
            with self.assertRaises(ValueError):
                check(other)

    def test_multiple_quotes_for_one_concern_need_one_owner_and_distinct_text(self):
        from evaluations.financegym_v2 import batch_recovery as recovery

        seen = {}

        def record(quote, item="R2", key="F1"):
            resolution = recovery.Resolution(finding=key, item=item, witness=quote)
            return recovery.note_resolution(
                {"F1": {"owners": ["R2", "R3"]}}, resolution, seen
            )

        first = "Revenue met the forecast."
        second = "Expense cuts also made a contribution."
        record(first)
        record(second)
        for quote, item, key in (
            (first, "R2", "F1"),
            ("Revenue met", "R2", "F1"),
            ("  " + second, "R2", "F1"),
            ("The issuer disagreed.", "R3", "F1"),
            (second, "R2", "F3"),
        ):
            with self.assertRaises(w.ModelContractError):
                record(quote, item, key)

    def test_capital_return_decisions_from_company_release(self):
        from evaluations.financegym_v2 import issuer_events as e
        from tests.test_financegym_announcements import EXHIBIT, PARENT, ROW, registry

        q = "Do Acorn’s capital return plans address its shareholders' concerns?"
        self.assertTrue(e.relevant(q))
        self.assertEqual(e.recent(registry(ROW), "701", "2023-05-10", q), [ROW])
        self.assertFalse(e.recent(registry(ROW), "701", "2023-05-08", q))
        lines = [
            "Acorn's Board approved a new share repurchase plan targeting $500 million in the next year.",
            "The Board also declared a cash dividend of $0.50 per share, payable in the next quarter.",
        ]
        raw = EXHIBIT.replace(
            b"</body>", "".join(f"<p>{s}</p>" for s in lines).encode() + b"</body>"
        )
        found = e.excerpts(raw, PARENT, ROW, "2023-05-10", "x.htm", q)
        passage = evidence.find_primary({}, found, q, "2023-05-10")
        for line in lines:
            self.assertTrue(any(line in p.text for p in passage.values()))

    def test_exact_question_periods_are_not_financial_quantities(self):
        q = "How important is the September quarter to reaching approval by the end of 2024?"
        dated = {
            "P1": {
                "url": "https://example.org",
                "edition": "https://example.org",
                "locator": "section",
                "available": DAY,
                "text": "Timing depends on the regulatory review.",
            }
        }

        def compile(period, unit=""):
            claim = w.Claim(
                mode="interpretation",
                text="Timing depends on review by {{Q|" + period + "}}" + unit + ".",
                citations=[{"passage": "P1", "quote": dated["P1"]["text"]}],
            )
            return w.compile_claim(claim, w.Task(q, DAY), dated, {})["text"]

        for token in ("September quarter", "the end of 2024"):
            self.assertIn(token, compile(token))
        for token in ("the end of 2025", "December quarter", "the beginning of 2024"):
            with self.assertRaises(ValueError):
                compile(token)
        with self.assertRaises(ValueError):
            compile("the end of 2024", "%")

    def test_chart_requires_matched_label_sequence_and_quoted_scale(self):
        header = "Net Interest Income ($ in millions)"
        row = "11,190 11,322 11,530 Net Interest Income Net Interest Margin 1Q23 2Q23 3Q23"

        def compile(chart=row, unit=header, shown="million dollars"):
            url = "https://example.org/release"
            passage = evidence.Passage(
                "Earnings",
                url,
                url,
                "SEC",
                DAY,
                "sec_current_report",
                "EX-99.2 release · 0701",
                chart + " " + unit,
            )
            claim = w.Claim(
                mode="fact",
                text="Net interest income was {{P1|11,530}} " + shown + ".",
                citations=[{"passage": "P1", "quote": v} for v in (chart, unit)],
            )
            return w.compile_claim(
                claim,
                w.Task("What were the latest results?", DAY),
                {"P1": passage.public()},
                {},
            )

        self.assertIn("11,530", compile()["text"])
        for changes in (
            {"unit": "Net Interest Expense ($ in millions)"},
            {"shown": "billion dollars"},
            {"chart": row.replace("2Q23", "3Q23")},
            {"chart": row.replace("11,190 ", "")},
            {"chart": row.replace("11,190", "11,530")},
            {"unit": header.replace("$", "€")},
        ):
            with self.assertRaises(ValueError):
                compile(**changes)

    def test_recover_only_unique_exact_quotation_with_no_rewrites(self):
        q = "How did the policy change affect asset values and borrowing costs, and what happens next?"
        ask = "How did the policy change affect ... borrowing costs"
        need = w.Need(
            anchor=ask,
            question="How did borrowing costs respond?",
            search=w.core.Search(query="borrowing costs", titles=[], filing_terms=""),
        )

        def resolve(query, anchor):
            plan = w.Plan(
                needs=[need.model_copy(update={"anchor": anchor})],
                requires_calculation=False,
            )
            return w.needs_for(w.Task(query, DAY), plan)["R1"].anchor

        for mark in ("...", "…"):
            self.assertEqual(resolve(q, ask.replace("...", mark)), q.split(",")[0])
        self.assertEqual(resolve(q, "asset values"), "asset values")
        for question, fragment in [
            (q, ask.replace("costs", "levels")),
            (q + " Compare borrowing costs.", ask),
            (q.replace("values and", "values? Compare"), ask),
            (q, "borrowing costs ... policy change"),
            (q, "How did ... cost"),
            (q, "the policy ... borrowing cos"),
        ]:
            with self.assertRaises(w.ModelContractError):
                resolve(question, fragment)

    def test_earnings_direction_is_distinct_from_zero_crossing(self):
        question = "Would you expect the company to report a quarterly adjusted loss per share?"
        task = w.Task(question, DAY)

        def check(base):
            return forecasting.diagnostic(task, {}, {"base_case": [{"text": base}]})

        for weak in (
            "If the charge exceeds operating profits, that will put earnings under pressure. A loss follows only if costs exceed profits.",
            "A decline would make a loss possible.",
            "I expect a significant earnings decline.",
        ):
            self.assertIn("base_case", check(weak))
        for strong in (
            "I lean toward an adjusted loss given the charge.",
            "A net profit remains more likely because of the starting margin.",
        ):
            self.assertNotIn("base_case", check(strong))
        self.assertFalse(
            forecasting.earnings_sign_issue(
                "What caused the adjusted loss per share?", ""
            )
        )

    def test_margin_requires_one_filing_one_period_and_correct_scale(self):
        def quarter(name, value):
            url = "https://example.org/filing"
            return evidence.Passage(
                "Issuer filing",
                url,
                url,
                "Aerobee Corp",
                "2023-07-21",
                "sec_xbrl",
                "income statement",
                f"{name} = {value} USD; period 2023-04-01 to 2023-06-30. SEC 10-Q filed 2023-07-21.",
            )

        income = quarter("OperatingIncomeLoss", 199)
        revenue = quarter("Revenues", 2000)
        url = "https://web.archive.org/web/20230802010101/https://ir.aerobee.org/q2.pdf"
        pdf = evidence.Passage(
            "Archived PDF",
            url,
            url,
            "ir.aerobee.org",
            "2023-08-02",
            "wayback",
            "archived passage",
            "Q2-2023 included 10.0% operating margin following a price increase.",
        )

        def choose(x=income, y=revenue, z=pdf, budget=3600):
            return list(
                evidence.find_primary(
                    {"P1": y},
                    [x, y, z],
                    "Does Aerobee's operating margin look sustainable?",
                    DAY,
                    chars=budget,
                ).values()
            )

        self.assertEqual(choose(), [income, pdf])
        self.assertFalse(choose(budget=50))
        for other in (
            replace(income, edition="https://example.org/other"),
            replace(income, available="2023-08-26"),
            replace(income, text=income.text.replace("USD", "EUR")),
            replace(income, text=income.text.replace("04-01", "01-01")),
            replace(income, text=income.text.replace("06-30", "06-29")),
        ):
            self.assertFalse(choose(x=other))
        for other in (
            replace(pdf, available="2023-09-01"),
            replace(pdf, publisher="other.com"),
            replace(pdf, text=pdf.text.replace("Q2", "Q1")),
            replace(pdf, text=pdf.text.replace("10.0%", "10.1%")),
        ):
            self.assertEqual(choose(z=other), [income])
