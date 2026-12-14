"""Regressions for the five-pass audit, through the same public entry points as a run."""

import json
import tempfile
import unittest
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from evaluations.financegym_v2 import calculations as calc
from evaluations.financegym_v2 import (
    coverage,
    forecasting,
    issuer_releases,
    policy_documents,
    workflow,
)
from evaluations.financegym_v2.evaluator import contract_demo, policy_transfer
from evaluations.financegym_v2.evidence import Passage, select
from evaluations.financegym_v2.gateway import direct_edition


def operation(name, left, right, unit, metric="Result"):
    return {
        "operator": name,
        "metric": metric,
        "unit": unit,
        "left": left,
        "right": right,
    }


def calculate(passages, *ops):
    return calc.compile_plan(calc.Plan(operations=list(ops)).operations, passages, None)


def source(text, url="https://issuer.example/a", page=1):
    return {
        "text": text,
        "edition": url,
        "url": f"{url}#page={page}",
        "locator": f"p. {page}",
    }


class Calculations(unittest.TestCase):
    def test_all_four_cross_filing_unit_combinations_and_formulas(self):
        for a, scale_a in [("360,000", "millions"), ("360", "billions")]:
            for b, scale_b in [("1,280,000", "millions"), ("1,280", "billions")]:
                with self.subTest(profit=scale_a, sales=scale_b):
                    p = {
                        "P1": source(
                            f"Amounts in {scale_a} of yen. Operating profit {a}"
                        ),
                        "P2": source(
                            f"Amounts in {scale_b} of yen. Net sales {b}",
                            "https://other.example/f",
                        ),
                    }
                    v, errors = calculate(
                        p, operation("ratio_percent", "P1:" + a, "P2:" + b, "percent")
                    )
                    self.assertFalse(errors)
                    self.assertEqual(Decimal(v["C1"]["value"]), Decimal("28.125"))
                    self.assertEqual(v["C1"]["evidence_ids"], ["P1", "P2"])
                    if scale_a != scale_b:
                        self.assertIn("1,000", v["C1"]["expression"])

    def test_same_page_header_across_chunks_and_parentheses(self):
        p = {
            "P1": source("Consolidated cash flows (in millions of dollars)"),
            "P2": source("Dividends (7,616) (7,252) (7,047)"),
            "P3": source(
                "Net income attributable to shareholders (in millions of dollars) $ 9,542 $ 9,771",
                page=2,
            ),
        }
        v, e = calculate(
            p,
            operation("absolute", "P2:(7,616)", None, "million dollars"),
            operation("divide", "C1", "P3:9,542", "ratio"),
        )
        self.assertFalse(e)
        self.assertEqual(
            Decimal(v["C2"]["value"]).quantize(Decimal(".01")), Decimal(".80")
        )
        self.assertEqual(calc.dependencies(["C2"], v), ["C1", "C2"])
        self.assertEqual(v["C1"]["expression"], "|(7,616)|")

    def test_dividend_payment_cannot_use_an_equity_income_adjustment(self):
        p = {
            "P1": source(
                "Amounts in millions. Equity (income) loss net of dividends (838) (615) Financing activities: Dividends (7,616) (7,252)"
            )
        }

        def amount(literal):
            return operation(
                "absolute", "P1:" + literal, None, "millions", "Cash dividends paid"
            )

        values, errors = calculate(p, amount("(838)"), amount("(7,616)"))
        self.assertIn("C1", errors)
        self.assertEqual(Decimal(values["C2"]["value"]), 7616)

    def test_wrong_currency_ambiguous_scale_wrong_page_and_duplicate_occurrence(self):
        op = operation("ratio_percent", "P1:30", "P2:50", "percent")
        for a, b in [
            ("Profit EUR 30 million", "Revenue USD 50 million"),
            ("Operating profit $ 30 $ 29", "Revenue $50 million"),
            ("Operating profit $30", "Revenue $50 million"),
            (
                "Income $30 million and adjusted income $30 billion",
                "Revenue $50 million",
            ),
        ]:
            self.assertIn(
                "C1",
                calculate(
                    {"P1": source(a), "P2": source(b, "https://other.example")}, op
                )[1],
            )
        self.assertIn(
            "C1",
            calculate(
                {
                    "P1": source("Profit 30 29", page=2),
                    "P2": source("Sales 50 49", page=3),
                },
                op,
            )[1],
        )
        self.assertIn(
            "C1",
            calculate(
                {
                    "P1": source("Profit 30 29"),
                    "P2": source("Sales 50 49", "https://other.example"),
                    "P3": source("Amounts in millions of dollars", page=5),
                },
                op,
            )[1],
        )

    def test_transitive_scaled_totals_and_basis_points(self):
        p = {
            "P1": source("Sales USD 2 billion"),
            "P2": source("Sales USD 500 million"),
            "P3": source("Tax rate 20 percent"),
            "P4": source("The yield is 125 basis points."),
        }
        ops = [
            operation("add", "P1:2", "P2:500", "USD millions"),
            operation("multiply", "C1", "P3:20", "USD millions"),
            operation("spread_basis_points", "P3:20", "P4:125", "basis points"),
        ]
        values, errors = calculate(p, *ops)
        self.assertFalse(errors)
        self.assertEqual(
            [Decimal(v["value"]) for v in values.values()], [2500, 500, 1875]
        )


class AnswerCoverage(unittest.TestCase):
    def test_shared_planner_reviewer_omission_is_repaired_or_withheld(self):
        base, lib = contract_demo.case()
        task = workflow.Task(
            base.question + " What percentage of Hulu did NBCUniversal own?",
            base.cutoff,
        )
        for repair in (False, True):

            def ask(stage, prompt, limit, repair=repair):
                draft = json.loads(contract_demo.response(stage, prompt, limit))
                if stage == "lead.revise" and repair:
                    ctx = json.loads(prompt["input"])
                    key = next(
                        k
                        for k, v in ctx["needs"].items()
                        if "percentage" in v["anchor"]
                    )
                    pid = next(
                        k
                        for k, v in ctx["passages"].items()
                        if "33% by NBCU" in v["text"]
                    )
                    claim = {
                        "mode": "fact",
                        "text": "NBCUniversal owned {{"
                        + pid
                        + "|33%}} of Hulu, subject to dilution.",
                        "citations": [
                            {
                                "passage": pid,
                                "quote": "33% by NBCU, subject to dilution",
                            }
                        ],
                    }
                    draft["answers"] = [{"need": key, "claims": [claim]}]
                return json.dumps(draft)

            result = workflow.research(task, lambda jobs, cutoff: lib, ask)
            if repair:
                memo = workflow.release(result)
                for item in ("33%", "8.61", "27.5"):
                    self.assertIn(item, memo)
            else:
                with self.assertRaises(ValueError):
                    workflow.release(result)

    def test_coordinated_metrics_and_real_answer_not_a_citation(self):
        q = "How much revenue and operating income did the company report?"
        self.assertEqual(
            coverage.missing(q, {"R1": SimpleNamespace(anchor=q)}),
            ["revenue", "operating income"],
        )
        self.assertEqual(
            coverage.missing(q, {"R1": SimpleNamespace(anchor="revenue")}),
            ["operating income"],
        )
        self.assertTrue(
            coverage.quantitative_issue(
                "operating income",
                "Operating income in 2024 [3](https://issuer.test/5).",
            )
        )
        self.assertIsNone(
            coverage.quantitative_issue(
                "operating income", "Operating profit was $8 million."
            )
        )
        self.assertIsNone(
            coverage.quantitative_issue(
                "operating income",
                "Operating income was not disclosed.",
                ["Operating profit was not disclosed."],
            )
        )
        self.assertTrue(
            coverage.quantitative_issue(
                "operating income", "Operating income increased 8%."
            )
        )
        self.assertTrue(
            coverage.quantitative_issue(
                "operating income", "Operating income was not disclosed."
            )
        )
        self.assertTrue(
            coverage.quantitative_issue(
                "What percentage did they own?", "They held a stake worth $12 million."
            )
        )


class Outlook(unittest.TestCase):
    def test_negations_actor_and_alternative(self):
        f = forecasting.main_directions
        self.assertEqual(f("I do not expect the committee to cut the rate."), set())
        self.assertEqual(f("The main case is a hold, with no rate cut."), {"within"})
        self.assertEqual(f("I do not expect rates to change."), {"within"})
        self.assertEqual(f("The target rate is unlikely to change."), {"within"})
        self.assertEqual(
            f("If yields rise, margins may fall because rates increase.", "margins"),
            {"lower"},
        )
        q = "What direction would you expect for interest rates at the next meeting?"
        task = workflow.Task(q, "2024-01-01")
        blocks = {
            "base_case": [{"text": "I do not expect rates to fall."}],
            "alternative": [{"text": "I do not expect rates to rise."}],
        }
        self.assertEqual(
            set(forecasting.diagnostic(task, {}, blocks)), {"base_case", "alternative"}
        )

    def test_authentic_prior_decisions_only_and_weak_comparator(self):
        def statement(stamp, text):
            url = policy_documents.statement_url(date.fromisoformat(stamp))
            return Passage(
                "Decision",
                url + "#page=1",
                url,
                "Federal Reserve",
                stamp,
                "publisher_pdf",
                "p. 1",
                text,
            )

        prior = statement(
            "2018-03-21",
            "The Committee decided to raise the target range for the federal funds rate to 1.50 to 1.75 percent.",
        )
        now = statement(
            "2018-05-02",
            "The Committee decided to maintain the target range for the federal funds rate at 1.50 to 1.75 percent.",
        )
        future = statement(
            "2018-06-13",
            "The Committee decided to raise the target range for the federal funds rate to 1.75 to 2 percent.",
        )
        cut = date.fromisoformat(now.available)
        self.assertEqual(
            [
                p.available
                for p in policy_documents.excerpts(
                    [
                        prior,
                        now,
                        future,
                        replace(
                            prior, edition=prior.edition.replace("gov/", "gov.example/")
                        ),
                    ],
                    cut,
                )
            ],
            [now.available, prior.available],
        )
        q = "What is the likely direction of the federal funds rate at the next meeting?"
        ref = forecasting.policy_reference(q, now.available, {"P1": now, "P2": future})
        self.assertFalse(ref["actionable"])
        self.assertEqual(ref["reference"], "within")

    def test_transfer_grader_rejects_changed_prediction(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "rates.csv").write_text("observation_date,DFEDTARU\n")
            (d / "2020-predictions.json").write_text(
                '{"rows": [], "rule_sha256": "wrong"}'
            )
            (d / "2020.sha256").write_text("old")
            with (
                patch.object(policy_transfer.study, "offline"),
                self.assertRaisesRegex(ValueError, "seal"),
            ):
                policy_transfer.grade(d, "2020")


class PublicSources(unittest.TestCase):
    def test_exchange_uses_dated_index_and_refuses_other_articles(self):
        day = date(2025, 4, 16)
        name = "cpr01_hugin_Press%20Release%20Quarterly%20Results%20Q1%202025.pdf"
        path = issuer_releases.ROOT + "2025/04/16/" + name

        def tr(stamp, nid, label):
            return f'<tr><td><span>{stamp}</span></td><td><a data-node-nid="{nid}">{label}</a></td></tr>'

        html = (
            tr("16 Apr 2025", "15", "ASML reports Q1 2025")
            + tr("18 Apr 2025", "16", "ASML reports Q1 2025")
            + tr("16 Apr 2025", "17", "Other firm Q1 2025")
        )
        requested = []

        def http(url, **kw):
            requested.append(url)
            return (
                html.encode()
                if "listview" in url
                else f'<a href="{path}">Original</a>'.encode()
            )

        urls = list(issuer_releases.leads("ASML", (2025, 1), day, http))
        self.assertEqual(urls, ["https://live.euronext.com" + path])
        self.assertEqual(len(requested), 2)
        self.assertIsNone(issuer_releases.pdf_route(urls[0], "2025-04-15"))
        self.assertIsNone(direct_edition(urls[0], str(day), b"not a PDF"))

    def test_sec_directory_is_identity_only_and_period_is_resolved(self):
        def http(url, **opts):
            if "/submissions/" in url:
                return b'{"cik": 789019, "fiscalYearEnd":"0630"}'
            return b'{"tag":"OperatingIncomeLoss","ccp":"CY2024Q1","data":[{"entityName":"MICROSOFT CORP","cik":789019,"val":"FUTURE VALUE"}]}'

        pair = issuer_releases.frame_issuer(
            http, (2024, 3), ["Microsoft"], date(2024, 4, 27)
        )
        self.assertEqual(pair, ("789019", "Microsoft"))
        self.assertEqual(
            issuer_releases.fiscal_period(
                http, pair[0], (2024, 3), "third quarter of 2024"
            ),
            (2024, 1),
        )
        self.assertEqual(
            issuer_releases.fiscal_period(
                http, pair[0], (2024, 1), "quarter ended March 2024"
            ),
            (2024, 1),
        )
        p = Passage(
            "SEC filing",
            "https://www.sec.gov/example",
            "https://www.sec.gov/example",
            "Microsoft",
            "2024-04-25",
            "sec_xbrl",
            "filing",
            "OperatingIncomeLoss = 27 USD; period 2024-01-01 to 2024-03-31.",
        )
        other = replace(
            p, text="GrossProfit = 46 USD; period 2024-01-01 to 2024-03-31."
        )
        self.assertEqual(
            list(
                select([other, p], ["operating income"], "2024-04-27", limit=1).values()
            ),
            [p],
        )
