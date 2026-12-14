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

    def test_forecast_schema_accepts_only_current_single_passages_including_repair(
        self,
    ):
        calls = []

        def ask(stage, prompt, limit, **kwargs):
            calls.append(stage)
            schema = prompt["text"]["format"]["schema"]
            props = schema["$defs"]["EvidenceBalance"]["properties"]
            for name in ("primary", "contrary"):
                self.assertEqual(
                    props[name], {"type": "string", "enum": ["P1", "P4", "P9"]}
                )
            return "bad json" if len(calls) == 1 else '{"hypotheses":[]}'

        notes = w.request(
            "forecast.analyze",
            w.ASTRA_63,
            "Forecast",
            {"passages": {"P9": {}, "P4": {}, "P1": {}}},
            w.FocusedOutlookNotes,
            300,
            ask,
        )
        self.assertEqual(calls, ["forecast.analyze", "forecast.analyze.format"])
        self.assertFalse(notes.hypotheses)
        msg = w.typed_prompt(w.ASTRA_63, "Forecast", {}, w.FocusedOutlookNotes)
        with self.assertRaises(w.ModelContractError):
            w.constrain_forecast_ids(msg, {"P1 and P4:": {}})
        w.constrain_forecast_ids(msg, {})
        self.assertEqual(
            msg["text"]["format"]["schema"]["properties"]["hypotheses"]["maxItems"], 0
        )

    def test_ranked_direction_survives_a_condition_about_tracking_guidance(self):
        self.assertTrue(
            w.ranked_comparison(
                "Net additions are more likely to come in below last quarter if conditions track management expectations."
            )
        )
        for text in (
            "Monitor whether sales are likely to come in below last quarter.",
            "Are sales likely to come in below the forecast? Watch demand.",
            "Track demand and monitor results below the target.",
            "I would monitor the appraisal process closely.",
        ):
            self.assertFalse(w.ranked_comparison(text))

    def test_repair_calculations_do_not_move_to_the_outlook(self):
        from types import SimpleNamespace

        from evaluations.financegym_v2 import batch_recovery as recovery

        groups = {
            "R2": [SimpleNamespace(text="Agreed change {{C5}}")],
            "R3": [SimpleNamespace(text="Measured share {{C1}}")],
        }
        rules = recovery.calculation_constraints(
            groups, {"base_case", "R3"}, {"C1": {}, "C5": {}, "C4": {}}
        )
        self.assertEqual(
            rules["keep_on_original_item"], {"R3": ["C1"], "base_case": []}
        )
        self.assertEqual(rules["unused_available"], ["C4"])

    def test_named_successor_only_preserves_the_horizon_actually_requested(self):
        def render(text, q, mode="conditional"):
            return w.question_horizon.relative_quarter(text, mode, q, w.adjacent_units)

        q = "What happened in first-quarter 2024? Will sales be higher in the second quarter?"
        text = "Sales are likely to rise in {{Q|the second quarter of 2024}} if volume holds."
        self.assertEqual(
            render(text, q),
            "Sales are likely to rise in the second quarter if volume holds.",
        )
        fiscal = q.replace("2024", "fiscal 2025")
        label = text.replace("2024", "fiscal 2025")
        self.assertEqual(
            render(label, fiscal),
            "Sales are likely to rise in the second quarter if volume holds.",
        )
        for malformed, question in (
            (text, fiscal),
            (label, q),
            (text.replace("2024", "2025"), q),
            (text.replace("second", "third"), q),
            (text.replace("}}", "}} million"), q),
            (text.replace("}}", "}} 2025"), q),
            (text.replace("are likely to rise", "rose"), q),
            (text, q + " Compare to 2022."),
            (text, q.replace("first", "fourth")),
            (text, q.replace("second quarter", "third quarter")),
            (text, q.replace("Will", "Did")),
        ):
            self.assertEqual(render(malformed, question), malformed)
        self.assertEqual(render(text, q, "fact"), text)

    def test_month_only_marker_cannot_change_a_named_meeting(self):
        question = "Is a reduction likely at the July policy decision?"
        raw = "I would lean toward a hold at the {{Q|July}} policy decision if inflation persists."

        def render(text, mode="conditional"):
            return w.question_horizon.named_meeting(
                text, mode, question, w.adjacent_units
            )

        expected = raw.replace("{{Q|July}}", "July")
        self.assertEqual(render(raw), expected)
        self.assertEqual(
            render(raw.replace("July}} policy decision", "July policy decision}}")),
            expected,
        )
        for bad in (
            raw.replace("July", "June"),
            raw.replace("policy decision", "rate meeting"),
            raw.replace("decision", "decision on 31 July"),
            raw.replace("I would lean toward", "The board chose"),
        ):
            self.assertEqual(render(bad), bad)
        self.assertEqual(render(raw, "fact"), raw)

    def test_named_quarter_spelling_keeps_the_original_question_period(self):
        _, pages = demo.case()
        p = pages[0].public()
        q = "How did demand change in first-quarter 2024 and what might come next?"
        phrase = "first quarter of 2024"
        claim = w.Claim(
            mode="conditional",
            text="If the reported trend in the {{Q|first quarter of 2024}} persists, sales could rise.",
            citations=[w.core.Ref(passage="P1", quote=p["text"][:54])],
        )

        def compile_with(period, question=q, mode="conditional"):
            return w.compile_claim(
                claim.model_copy(
                    update={"text": claim.text.replace(phrase, period), "mode": mode}
                ),
                w.Task(question, "2024-04-30"),
                {"P1": p},
                {},
            )

        self.assertIn(phrase, compile_with(phrase)["text"])
        fiscal = q.replace("first-quarter 2024", "first quarter of fiscal 2024")
        self.assertIn(
            "first quarter of fiscal 2024",
            compile_with("fiscal Q1 2024", fiscal)["text"],
        )
        for changed in ("fiscal Q2 2024", "calendar Q1 2024", "fiscal Q1 2025"):
            with self.assertRaises(ValueError):
                compile_with(changed, fiscal)
        for wrong in (
            "third quarter of 2024",
            "first quarter of 2025",
            "first quarter of 2024 million",
            "first fiscal quarter of 2024",
        ):
            with self.assertRaises(ValueError):
                compile_with(wrong)
        for context in (
            q.replace("first-", "fiscal first-"),
            q.replace("2024", "2024/25"),
            q.replace("first-", "prior first-half "),
        ):
            with self.assertRaises(ValueError):
                compile_with(phrase, context)
        with self.assertRaises(ValueError):
            compile_with(phrase, mode="fact")

    def test_next_month_keeps_the_named_horizon_and_no_added_year(self):
        q = "How did September 2023 prices move? Will growth slow in October?"
        proposal = (
            "I would expect less pressure in {{Q|October 2023}} if energy is flat."
        )

        def render(text, question=q, mode="conditional"):
            return w.question_horizon.requested_month(
                text, mode, question, w.adjacent_units
            )

        self.assertEqual(render(proposal), proposal.replace("October 2023", "October"))
        for wrong in ("October 2024", "November 2023", "October 1 2023"):
            label = proposal.replace("October 2023", wrong)
            self.assertEqual(render(label), label)
        for changed in (
            q.replace("September", "August"),
            q.replace("Will", "Did"),
            q + " Compare August.",
            q.replace("October?", "October 2024?"),
        ):
            self.assertEqual(render(proposal, changed), proposal)
        self.assertEqual(render(proposal, mode="fact"), proposal)
        for suffix in (" 31", " in 2026", " million", "/year"):
            text = proposal.replace("}}", "}}" + suffix)
            self.assertEqual(render(text), text)
        rollover = q.replace("September", "December").replace("October", "January")
        self.assertIn(
            "{{Q|January}}",
            render(proposal.replace("October 2023", "January 2024"), rollover),
        )
        prior = proposal.replace("October 2023", "January 2023")
        self.assertEqual(render(prior, rollover), prior)

    def test_rate_acceleration_uses_prior_quarter_as_the_hurdle(self):
        q = (
            "What drove unit growth in the second quarter of fiscal 2024? "
            "Will year-over-year unit growth be lower in the third quarter?"
        )
        guide = forecast_budget.growth_comparison(q)
        self.assertIn("Q3 year-over-year growth with Q2", guide)
        self.assertIsNone(forecast_budget.growth_comparison(q, {"kind": "custom"}))
        for other in (
            q.replace("third", "fourth"),
            q.replace("third quarter", "third quarter of 2025"),
            q.replace("lower in", "lower than last year in"),
            q.replace("year-over-year unit growth", "unit volume"),
            q.replace("lower", "higher than 7%"),
        ):
            self.assertIsNone(forecast_budget.growth_comparison(other))

        def check(text, enabled=True):
            findings = {}
            ctx = {"growth_comparison": guide} if enabled else {}
            forecast_budget.check_growth_reversal(
                ctx, {"reversal": [{"text": text}]}, findings
            )
            return set(findings)

        for text in (
            "Change my view if orders point to growth at or above the year-earlier 5% benchmark.",
            "Switch to acceleration if demand signals growth above the prior-year 6%.",
        ):
            self.assertEqual(check(text), {"reversal"})
            self.assertFalse(check(text, False))
        for text in (
            "Reverse if orders imply growth at or above the preceding quarter's 4%.",
            "If orders rise, 4% is enough to match the prior quarter, even below the year-earlier 5%.",
            "Last year's comparison is difficult, but a steady 4% pace would change this view.",
        ):
            self.assertFalse(check(text))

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

    def test_older_gdp_header_and_component_question_keep_the_source_text(self):
        header = "Line 2023 2023 Line2024\nQ4 Q1 Q2"
        q = "What do private inventories and consumption show about real GDP in Q2 2024?"
        snippet = self.table.replace("Line 2023 2024 Line\nQ1 Q2", header).replace(
            "-0.34", "0.21 -0.34"
        )
        p = replace(self.p, text=snippet)

        def find(p, question=q):
            return release_tables.contribution_rows(
                [p], [p.edition], question, evidence.day("2024-07-25"), 1600
            )

        [source] = find(p)
        self.assertIn("Line2024", source.text)
        self.assertEqual(
            release_tables.bea_basis(source.public(), "0.82"), release_tables.PP
        )
        self.assertFalse(find(p, q.replace("2024", "2025")))
        for defect in ("Line2023", "Line2026", "Line2024a", "Year2024"):
            self.assertFalse(find(replace(p, text=snippet.replace("Line2024", defect))))
        self.assertFalse(find(replace(p, available="2024-07-26")))
        self.assertFalse(
            find(
                replace(
                    p,
                    edition="https://example.com/report.pdf",
                    url="https://example.com/report.pdf#page=7",
                )
            )
        )
        self.assertFalse(
            find(p, "How is inventory turnover affecting the gross margin?")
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
