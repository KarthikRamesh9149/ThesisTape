"""Safeguards for reviewed partial answers, forecast evidence and vintage tables."""

import json
import unittest
from dataclasses import replace

from evaluations.financegym_v2 import (
    evidence,
    forecast_budget,
    issuer_events,
    ownership,
    release_tables,
)
from evaluations.financegym_v2 import (
    workflow as w,
)
from evaluations.financegym_v2.calculations import Plan, compile_plan
from evaluations.financegym_v2.evaluator import contract_demo as demo


class ReviewTests(unittest.TestCase):
    def run_case(self, change):
        seen = {}
        task, pages = demo.case()

        def ask(stage, prompt, limit, **kwargs):
            seen[stage] = json.loads(prompt["input"])
            data = json.loads(demo.response(stage, prompt, limit))
            change(stage, data)
            return json.dumps(data)

        return w.research(
            task, lambda *_: pages, ask, arm="adaptive", allow_repair=False
        ), seen

    @staticmethod
    def bad_extra(stage, data):
        if stage == "lead.memo":
            claims = data["answers"][0]["claims"]
            claims.append(
                {**claims[0], "text": "Another {{P1|$33 billion}} would be paid."}
            )

    def test_preserve_checked_claims_only_before_review(self):
        result, seen = self.run_case(self.bad_extra)
        memo = w.release(result)
        self.assertNotIn("$33 billion", memo)
        self.assertIn("$8.61 billion", memo)
        self.assertIn("R1", result["history"][0]["excluded_draft_errors"])
        self.assertIn("excluded_draft_errors_not_evidence", seen["review.initial"])
        result["memo"] += " More words."
        with self.assertRaises(ValueError):
            w.release(result)

    def test_missing_direct_coverage_after_exclusion_is_never_released(self):
        for mark in ("partial", "wrong", "missing"):

            def change(stage, data, mark=mark):
                self.bad_extra(stage, data)
                if stage == "review.initial":
                    next(c for c in data["checks"] if c["item"] == "R1")["grade"] = mark

            result, _ = self.run_case(change)
            self.assertIn("preservation", result["reasons"])
            with self.assertRaises(ValueError):
                w.release(result)

    def test_uncited_primary_fact_still_blocks(self):
        def change(stage, data):
            if stage == "lead.memo":
                claims = data["answers"][0]["claims"]
                claims.insert(
                    0, {**claims[0], "text": "The first payment is {{P1|$99 billion}}."}
                )

        r, _ = self.run_case(change)
        self.assertEqual(r["state"], "withheld")
        self.assertNotIn("excluded_draft_errors", r["history"][0])

    def test_one_source_and_unbound_weights(self):
        for value in ("observed", "assumption", "bad"):

            def change(stage, data, value=value):
                if stage == "forecast.analyze":
                    balance = data["hypotheses"][0]["balance"]
                    balance["confidence"] = "high"
                    if value == "bad":
                        balance["contrary"] = "P9999"
                    else:
                        balance["primary_signal"] = value

            r, calls = self.run_case(change)
            handed = calls["lead.memo"]["forecast_notes_to_verify"]
            if value == "bad":
                self.assertEqual(handed, [])
                self.assertEqual(
                    r["forecast_checks"][0]["decision"], "unbound evidence balance"
                )
            else:
                status = handed[0]["balance"]
                self.assertTrue(status["same_or_unverified_edition"])
                self.assertEqual(
                    status["confidence"], "low" if value == "assumption" else "moderate"
                )

    def test_resolver_and_title_require_unique_legal_prefix(self):
        names = issuer_events.hints(
            ["Alloy and Coatings — Reports First Quarter 2024"], ""
        )
        rg = {"a": {"title": "Alloy & Coatings Inc", "cik_str": 22, "ticker": "XAC"}}
        self.assertEqual(
            ownership.issuers(rg, names, ""), [("22", ["Alloy and Coatings"])]
        )
        rg["b"] = {"title": "Alloy and Coatings Corp", "cik_str": 21, "ticker": "XB"}
        self.assertFalse(ownership.issuers(rg, names, ""))
        self.assertFalse(ownership.issuers(rg, ["Alloy segment FY2024"], ""))

    def test_period_gap_ignores_guidance_and_other_years(self):
        _, pages = demo.case()
        q = "How did fiscal first quarter 2024 sales change, and will Q2 2024 improve?"
        for title, body, missing in [
            ("Q1 2023", "Net sales fell 6%.", True),
            ("Q1 2024", "Management expects a 6% gain.", True),
            ("Q2 2024", "Net sales grew 5%.", True),
            ("First quarter of 2024", "Net sales grew 5%.", False),
        ]:
            p = replace(pages[0], title=title, text=body)
            self.assertEqual(forecast_budget.missing_report_period(q, [p]), missing)


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.url = "https://www.bea.gov/sites/default/files/2024-07/gdp2q24-adv.pdf"
        self.q = "What did inventories and final sales do in Q2 2024?"
        self.prefix = (
            "\nSeasonally adjusted at annual rates\nLine 2023 2024 Line\nQ1 Q2\n"
        )
        self.raw = (
            "Table 1. Real Gross Domestic Product and Related Measures: Percent Change from Preceding Period"
            + self.prefix
            + "29 Final sales of domestic product 2.9 1.8 2.0 29\n"
            "31 Final sales to domestic purchasers 2.3 2.4 2.7 31\n"
            "32 Final sales to private domestic\npurchasers 1.9 2.6 2.6 32\n"
            "Current-dollar measures:\n40 Final sales to domestic purchasers 8.9 5.7 5.1 40"
        )
        self.p = evidence.Passage(
            "GDP",
            self.url + "#page=7",
            self.url,
            "Bureau of Economic Analysis",
            "2024-07-25",
            release_tables.TABLE_KIND,
            "p. 7",
            release_tables.real_sales(self.raw),
        )
        self.table = (
            "Table 2. Contributions to Percent Change in Real Gross Domestic Product"
            + self.prefix
            + "Percentage points at annual rates:\n40 Change in private inventories -0.34 -0.42 0.82 40"
        )

    def sales(self, p, question=None, limit=1600):
        return release_tables.final_sales_rows(
            [p], [p.edition], question or self.q, evidence.day("2024-07-25"), limit
        )

    def test_get_current_rows_on_each_basis_only(self):
        [row] = self.sales(self.p)
        self.assertNotIn("5.1", row.text)
        self.assertIn("private domestic purchasers 1.9", row.text)
        self.assertFalse(
            self.sales(self.p, "What did final sales do in the first quarter of 2024?")
        )
        self.assertFalse(self.sales(self.p, limit=10))
        for change in (
            {"available": "2024-07-26"},
            {"url": self.url + "#page=6"},
            {"text": self.p.text.replace("Q1 Q2", "Q2 Q1")},
            {"text": self.p.text.replace("Q1 Q2", "Q2 Q3")},
            {"text": self.p.text.replace("2.7 31", "2.7 32")},
            {"edition": "https://unrelated.example/a"},
        ):
            self.assertFalse(self.sales(replace(self.p, **change)), change)
        self.assertIsNone(
            release_tables.real_sales(self.raw.replace("Line 2023 2024 Line", ""))
        )

    def test_scope_and_basis_follow_the_original_row(self):
        [row] = self.sales(self.p)
        src = row.public()
        quote = row.text.splitlines()[5]
        self.assertEqual(
            release_tables.bea_basis(src, "2.7", [quote]), release_tables.PERCENT
        )
        self.assertIsNone(
            release_tables.bea_basis(
                src, "2.7", [quote], "Final sales of domestic product"
            )
        )
        self.assertIsNone(release_tables.bea_basis(src, "2.7", [quote[:30]]))
        claim = w.Claim(
            mode="fact",
            text="Final sales to domestic purchasers rose {{P1|2.7}} percent.",
            citations=[w.core.Ref(passage="P1", quote=quote)],
        )
        task = w.Task(self.q, "2024-07-26")
        self.assertIn(
            "2.7 percent", w.compile_claim(claim, task, {"P1": src}, {})["text"]
        )
        for s in ("percentage points", "million dollars"):
            with self.assertRaises(ValueError):
                w.compile_claim(
                    claim.model_copy(update={"text": claim.text.replace("percent", s)}),
                    task,
                    {"P1": src},
                    {},
                )

    def test_inventory_swing_requires_a_matching_signed_row(self):
        p = replace(
            self.p,
            kind="publisher_pdf",
            text=self.table,
            locator="p. 8",
            url=self.url + "#page=8",
        )
        op = Plan(
            operations=[
                {
                    "metric": "Inventory swing",
                    "operator": "subtract",
                    "unit": "percentage points",
                    "left": "P1:0.82",
                    "right": "P1:-0.42",
                }
            ]
        )

        def evaluate(src):
            return compile_plan(op.operations, {"P1": src.public()}, None)

        values, errors = evaluate(p)
        self.assertFalse(errors)
        self.assertEqual(values["C1"]["value"], "1.24")
        for before, after in (
            ("points", "dollars"),
            ("0.82 40", "0.82 41"),
            ("-0.42", "0.42"),
            ("Q1 Q2", "Q3 Q4"),
        ):
            self.assertFalse(
                evaluate(replace(p, text=p.text.replace(before, after)))[0]
            )
