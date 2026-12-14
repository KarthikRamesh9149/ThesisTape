"""Cumulative revenue is a separately scoped, directly filed flow."""

import json
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from evaluations.financegym_v2 import evidence
from evaluations.financegym_v2 import filing_quarters as filings
from evaluations.financegym_v2.gateway import PublicGateway
from evaluations.financegym_v2.workflow import Task
from scripts.research_desk_agent import Search
from tests import test_financegym_v2_filing_quarters as fixtures

QUESTION = (
    "What second-half sales does Example need for its fiscal 2025 revenue outlook?"
)
END = "2024-09-05"
ANNUAL = ("0000001234-24-000001", "2024-03-04", "10-K", "2024-01-28")


class CumulativeRevenue(TestCase):
    def setUp(self):
        self.f = fixtures.FilingQuarterTests()
        self.f.setUp()
        self.periods = [ANNUAL, self.f.previous, self.f.current]
        self.f.submissions["filings"]["recent"] = fixtures.index(self.periods)
        self.quarter = {**self.f.period, "val": 72000000}
        self.first = {**self.quarter, "start": "2024-01-29", "val": 137000000}
        self.facts = self.f.facts["facts"]["us-gaap"]
        self.facts["SalesRevenueNet"] = {"units": {"USD": [self.quarter, self.first]}}

    def docs(self, **kwargs):
        return filings.quarterly_docs(
            self.f.http, "1234", (2025, 2), END, include_ytd=True, **kwargs
        )

    def nine_month_fixture(self, archived=False):
        annual = (ANNUAL[0], "2024-02-21", "10-K", ANNUAL[3])
        q3 = ("0000001234-24-000030", "2024-11-27", "10-Q", "2024-10-27")
        quarter = {
            **self.quarter,
            "accn": q3[0],
            "filed": q3[1],
            "fp": "Q3",
            "end": q3[-1],
            "start": "2024-07-29",
            "val": 93000000,
        }
        self.facts["SalesRevenueNet"] = {
            "units": {
                "USD": [quarter, {**quarter, "start": "2024-01-29", "val": 230000000}]
            }
        }
        shard = {
            "name": "CIK0000001234-submissions-001.json",
            "filingFrom": "2023-01-28",
            "filingTo": annual[1],
        }
        periods = [self.f.previous, self.f.current, q3]
        self.f.submissions["filings"] = {
            "recent": fixtures.index(periods if archived else [annual, *periods]),
            "files": [
                shard,
                {
                    **shard,
                    "name": "CIK0000001234-submissions-002.json",
                    "filingTo": "2024-02-20",
                },
                {
                    **shard,
                    "name": "https://elsewhere.invalid/index.json",
                    "filingTo": "2024-02-22",
                },
            ],
        }

        def http(url, *, max_bytes):
            if url.endswith("/" + shard["name"]):
                self.f.calls.append(url)
                return json.dumps(fixtures.index([annual])).encode()
            return self.f.http(url, max_bytes=max_bytes)

        return http

    def test_nine_month_shard_is_bounded_and_only_when_annual_is_missing(self):
        def docs(archived, include=True):
            self.f.calls.clear()
            return filings.quarterly_docs(
                self.nine_month_fixture(archived),
                "1234",
                (2025, 3),
                "2024-11-28",
                include_ytd=include,
            )

        inline = docs(False)
        self.assertEqual(len(inline), 2)
        self.assertEqual(len(self.f.calls), 2)
        self.assertEqual(docs(True), inline)
        self.assertEqual(len(self.f.calls), 3)
        self.assertTrue(self.f.calls[-1].endswith("CIK0000001234-submissions-001.json"))
        self.assertEqual(docs(True, False), inline[:1])
        self.assertEqual(len(self.f.calls), 2)
        http = self.nine_month_fixture(True)
        self.f.calls.clear()
        for shard in self.f.submissions["filings"]["files"]:
            shard["filingTo"] = "2023-12-15"
        self.assertEqual(
            filings.quarterly_docs(
                http, "1234", (2025, 3), "2024-11-28", include_ytd=True
            ),
            inline[:1],
        )
        self.assertEqual(len(self.f.calls), 2)

    def test_explicit_nine_month_sales_query_takes_precedence_over_future_q4(self):
        task = Task(
            "What Q4 FY2025 revenue is needed to reach the FY2025 target?", "2024-11-28"
        )
        with TemporaryDirectory() as temp:
            gateway = PublicGateway(
                task, Path(temp), Path(temp), http=self.nine_month_fixture(True)
            )

            def lookup(q):
                return gateway._quarterly_filing(
                    Search(
                        query="Example Inc " + q, titles=["Example"], filing_terms=""
                    ),
                    task.cutoff,
                )

            rows = lookup("first nine months revenue fiscal 2025")
            self.assertEqual(lookup("first nine months revenue fiscal 2025"), rows)
            self.assertEqual(len(self.f.calls), 4)
            [cum] = [p for p in rows if "first nine months" in p.title]
            self.assertIn("230000000 USD", cum.text)
            self.assertIn("2024-01-29 to 2024-10-27", cum.text)
            for query in (
                "Q4 FY2025 revenue",
                "first nine months revenue FY2024",
                "calendar nine months sales",
                "first half revenue",
            ):
                with self.subTest(query=query):
                    self.assertFalse(
                        any("first nine months" in p.title for p in lookup(query))
                    )

    def test_unavailable_annual_shard_does_not_discard_the_quarter(self):
        http = self.nine_month_fixture(True)
        attempts = []

        def flaky(url, *, max_bytes):
            if "-submissions-" in url:
                attempts.append(url)
                raise TimeoutError
            return http(url, max_bytes=max_bytes)

        rows = filings.quarterly_docs(
            flaky, "1234", (2025, 3), "2024-11-28", include_ytd=True
        )
        self.assertEqual(len(attempts), 1)
        self.assertEqual(len(rows), 1)
        self.assertIn("93000000 USD", rows[0]["blocks"][0])

    def test_retain_quarter_and_verified_year_to_date_with_original_boundaries(self):
        before = filings.quarterly_docs(self.f.http, "1234", (2025, 2), END)
        current, cumulative = self.docs()
        self.assertEqual(before, [current])
        self.assertEqual(cumulative["url"], current["url"])
        self.assertEqual(cumulative["available"], current["available"])
        self.assertIn("first half revenue", cumulative["proof"]["locator"])
        self.assertEqual(
            cumulative["blocks"],
            [
                "SalesRevenueNet = 137000000 USD; period 2024-01-29 to 2024-07-28. SEC 10-Q filed 2024-08-28."
            ],
        )
        self.assertNotIn("137000000", str(current))
        self.assertEqual(self.f.calls[:2], self.f.calls[2:])
        self.assertFalse(
            filings.quarterly_docs(
                self.f.http, "1234", (2025, 2), "2024-08-27", include_ytd=True
            )
        )

    def test_never_use_a_guess_from_days_a_future_filing_or_an_ambiguous_total(self):
        for annual in (
            None,
            (*ANNUAL[:3], "2024-01-27"),
            (ANNUAL[0], "2024-09-10", "10-K", ANNUAL[-1]),
            (ANNUAL[0], ANNUAL[1], "10-Q", ANNUAL[-1]),
        ):
            self.f.submissions["filings"]["recent"] = fixtures.index(
                ([annual] if annual else []) + self.periods[1:]
            )
            self.assertEqual(len(self.docs()), 1)
        self.f.submissions["filings"]["recent"] = fixtures.index(self.periods)
        for amounts in (
            {"USD": [self.quarter], "EUR": [self.first]},
            {"USD": [self.quarter, self.first, {**self.first, "val": 999}]},
            {"USD": [self.quarter, {**self.first, "fy": 2024}]},
            {"USD": [self.quarter, {**self.first, "fp": "Q1"}]},
            {"USD": [self.quarter, {**self.first, "start": "2024-02-01"}]},
            {"USD": [self.quarter, {**self.first, "end": "2024-07-25"}]},
            {"USD": [self.first]},
        ):
            self.facts["SalesRevenueNet"]["units"] = amounts
            self.assertEqual(len(self.docs()), 1)

    def test_guidance_scope_and_actual_gateway_delivery(self):
        self.assertEqual(filings.guidance_period(QUESTION), (2025, 2))
        self.assertEqual(
            filings.guidance_period(
                "How much revenue remains after nine months for FY2025 guidance?"
            ),
            (2025, 3),
        )
        for absent in (
            "What was first-half revenue for fiscal 2025?",
            "Is annual sales guidance plausible for fiscal 2025?",
            "What is the FY2025 second-half margin outlook?",
            "How does first-half revenue affect the FY2025 and FY2024 targets?",
        ):
            self.assertIsNone(filings.guidance_period(absent))
        query = "Example Inc fiscal 2025 first half revenue and annual guidance"
        job = Search(query=query, titles=["Example"], filing_terms="")
        with TemporaryDirectory() as temp:
            task = Task(QUESTION, END)
            gateway = PublicGateway(task, Path(temp), Path(temp), http=self.f.http)
            pool = gateway._quarterly_filing(job, END)
            self.assertEqual(pool, gateway._quarterly_filing(job, END))
        result = evidence.select(pool, [query], END)
        [ytd] = [p for p in result.values() if "first half revenue" in p.locator]
        self.assertEqual(ytd.publisher, "Example")
        self.assertEqual(ytd.kind, "sec_xbrl")
        self.assertIn("137000000 USD", ytd.text)


class SeasonalRevenue(TestCase):
    def setUp(self):
        self.base = CumulativeRevenue()
        self.base.setUp()
        self.f = self.base.f
        self.last = ANNUAL
        self.prior = [
            ("0000001234-23-000001", "2023-03-02", "10-K", "2023-01-29"),
            ("0000001234-23-000002", "2023-05-27", "10-Q", "2023-04-30"),
            ("0000001234-23-000003", "2023-08-27", "10-Q", "2023-07-30"),
            ("0000001234-23-000004", "2023-11-27", "10-Q", "2023-10-29"),
        ]
        self.history = [*self.prior, *self.base.periods]
        self.set_index(self.history)
        self.units = self.base.facts["SalesRevenueNet"]["units"]
        self.half = self.fact(self.prior[2], "Q2", 121000000)
        self.annual = self.fact(self.last, "FY", 271000000)
        self.units["USD"].extend([self.half, self.annual])

    def fact(self, key, fp, value):
        accn, filed, form, end = key
        return {
            "accn": accn,
            "filed": filed,
            "form": form,
            "end": end,
            "start": "2023-01-30",
            "fy": 2024,
            "fp": fp,
            "val": value,
        }

    def set_index(self, rows):
        self.f.submissions["filings"]["recent"] = fixtures.index(rows)

    def test_prior_pair_uses_original_accessions_and_supports_checked_residual(self):
        from evaluations.financegym_v2 import calculations, filing_narrative

        self.units["USD"].extend(
            [
                self.half.copy(),
                self.annual.copy(),
                {
                    **self.base.first,
                    "start": self.half["start"],
                    "end": self.half["end"],
                    "val": self.half["val"],
                },
            ]
        )
        current, ytd, prior, annual = self.base.docs()
        self.assertEqual(len(self.f.calls), 2)
        self.assertEqual(current["url"], ytd["url"])
        self.assertIn("prior fiscal 2024 first half revenue", prior["title"])
        self.assertIn("prior fiscal 2024 full year revenue", annual["title"])
        for p, fact in ((prior, self.half), (annual, self.annual)):
            self.assertIn(fact["accn"], p["url"])
            self.assertEqual(p["available"], fact["filed"])
            self.assertEqual(p["proof"]["accession"], fact["accn"])
            self.assertIsNone(filing_narrative.locator(p["proof"]))
            self.assertIn(f"period {fact['start']} to {fact['end']}", p["blocks"][0])
        rows = evidence.archived_passages(
            {"request": {"max_date": END}, "sources": [prior, annual]}, END
        )
        plan = calculations.Plan.model_validate(
            {
                "operations": [
                    {
                        "operator": "subtract",
                        "metric": "Prior remaining sales",
                        "unit": "USD million",
                        "left": "P2:271000000",
                        "right": "P1:121000000",
                    }
                ]
            }
        )
        vals, errors = calculations.compile_plan(
            plan.operations, {"P1": rows[0].public(), "P2": rows[1].public()}, None
        )
        self.assertFalse(errors)
        self.assertEqual(Decimal(vals["C1"]["value"]), 150)
        self.assertEqual(vals["C1"]["evidence_ids"], ["P1", "P2"])
        self.assertEqual(
            filings.quarterly_docs(self.f.http, "1234", (2025, 2), END), [current]
        )

    def test_crowded_selection_restores_a_complete_same_issuer_pair_or_neither(self):
        from dataclasses import replace

        rows = evidence.archived_passages(
            {"request": {"max_date": END}, "sources": self.base.docs()}, END
        )
        ytd, prior, annual = rows[-3:]
        visible = {"P1": ytd}
        extra = evidence.find_primary(visible, rows + rows, QUESTION, END)
        self.assertEqual(list(extra.values()), [prior, annual])
        self.assertEqual(
            list(evidence.find_primary({"P1": rows[0]}, rows, QUESTION, END).values()),
            [ytd, prior, annual],
        )
        complete = {**visible, "P2": prior, "P3": annual}
        self.assertFalse(evidence.find_primary(complete, rows, QUESTION, END))
        for mutant in (
            replace(prior, url=prior.url.replace("data/1234/", "data/9999/")),
            replace(prior, text=prior.text.replace(" USD;", " EUR;")),
            replace(prior, locator=prior.locator.replace("2024", "2022")),
            replace(prior, available="2025-01-01"),
        ):
            self.assertFalse(
                evidence.seasonal_revenue_evidence(
                    visible, [annual, mutant], QUESTION, evidence.day(END), 1000
                )
            )
        self.assertFalse(
            evidence.seasonal_revenue_evidence(
                visible, rows, QUESTION, evidence.day(END), len(prior.text)
            )
        )
        self.assertFalse(
            evidence.seasonal_revenue_evidence(
                {}, rows, QUESTION, evidence.day(END), 1000
            )
        )
        self.assertFalse(
            evidence.seasonal_revenue_evidence(
                visible,
                [
                    *rows,
                    replace(prior, text=prior.text.replace("121000000", "121000001")),
                ],
                QUESTION,
                evidence.day(END),
                1000,
            )
        )

    def test_nine_month_comparison_and_no_extra_gateway_requests(self):
        self.base.nine_month_fixture(False)
        current = ("0000001234-24-000030", "2024-11-27", "10-Q", "2024-10-27")
        self.set_index([*self.history, current])
        rows = self.base.facts["SalesRevenueNet"]["units"]["USD"]
        rows.extend([self.half, self.fact(self.prior[3], "Q3", 205000000), self.annual])
        task = Task(
            "What Q4 FY2025 revenue is needed to reach the FY2025 target?", "2024-11-28"
        )
        with TemporaryDirectory() as tmp:
            gateway = PublicGateway(task, Path(tmp), Path(tmp), http=self.f.http)
            job = Search(
                query="Example fiscal 2025 first nine months revenue",
                titles=["Example"],
                filing_terms="",
            )
            pool = gateway._quarterly_filing(job, task.cutoff)
            self.assertEqual(pool, gateway._quarterly_filing(job, task.cutoff))
            self.assertEqual(len(self.f.calls), 3)
        prior = [p for p in pool if "prior fiscal" in p.locator]
        self.assertEqual(len(prior), 2)
        self.assertIn("205000000 USD", prior[0].text)
        self.assertNotIn("121000000 USD", str(prior))
        self.assertEqual({p.publisher for p in prior}, {"Example"})

    def test_wrong_period_currency_concept_accession_and_conflicting_amounts(self):
        base = [self.base.quarter, self.base.first]
        for change in (
            {"fy": 2023},
            {"fp": "Q1"},
            {"start": "2023-05-01"},
            {"end": "2023-07-29"},
            {"filed": "2023-08-26"},
            {"form": "10-K"},
            {"accn": "0000004321-23-000003"},
            {"filed": "2025-01-01"},
            {"val": True},
        ):
            with self.subTest(change=change):
                self.units["USD"] = [*base, self.annual, {**self.half, **change}]
                self.assertEqual(len(self.base.docs()), 2)
        for extra in (
            {**self.half, "val": 122000000},
            {**self.annual, "val": 270000000},
            {
                **self.base.first,
                "start": self.half["start"],
                "end": self.half["end"],
                "val": 100000000,
            },
        ):
            self.units["USD"] = [*base, self.half, self.annual, extra]
            self.assertEqual(len(self.base.docs()), 2)
        self.units["USD"] = [*base, self.half]
        self.units["EUR"] = [self.annual]
        self.base.facts["Revenues"] = {"units": {"USD": [self.annual]}}
        self.assertEqual(len(self.base.docs()), 2)
        self.units["USD"] = [*base, self.annual]
        self.assertEqual(len(self.base.docs()), 2)

    def test_do_not_infer_missing_or_ambiguous_fiscal_boundaries(self):
        amended = ("0000001234-24-000011", "2024-09-04", "10-Q/A", self.prior[2][-1])
        for rows in (
            self.history[1:],
            [r for r in self.history if r != self.prior[1]],
            [r for r in self.history if r != self.prior[3]],
            [*self.history, amended],
            [(*self.prior[0][:3], "2023-01-27"), *self.history[1:]],
            [*self.history, (*self.prior[2][:3], "2023-08-01")],
        ):
            with self.subTest(rows=rows):
                self.set_index(rows)
                self.assertEqual(len(self.base.docs()), 2)
        self.set_index([*self.history, (amended[0], "2024-09-06", *amended[2:])])
        self.assertEqual(len(self.base.docs()), 4)
