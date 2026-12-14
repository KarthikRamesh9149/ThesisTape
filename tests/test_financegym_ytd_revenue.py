"""Cumulative revenue is a separately scoped, directly filed flow."""

import json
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
