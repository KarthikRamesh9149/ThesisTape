import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from evaluations.financegym_v2 import filing_quarters, issuer_releases
from evaluations.financegym_v2.gateway import PublicGateway
from evaluations.financegym_v2.workflow import Task
from scripts.research_desk_agent import Search

ORIGINAL = "0000001234-24-000010"
AMENDED = "0000001234-24-000020"
PREVIOUS = "0000001234-24-000005"


def index(rows):
    return {
        k: [row[i] for row in rows]
        for i, k in enumerate(("accessionNumber", "filingDate", "form", "reportDate"))
    }


class FilingQuarterTests(unittest.TestCase):
    def setUp(self):
        self.current = (ORIGINAL, "2024-08-28", "10-Q", "2024-07-28")
        self.previous = (PREVIOUS, "2024-05-29", "10-Q", "2024-04-28")
        self.amendment = (AMENDED, "2024-09-30", "10-Q/A", "2024-07-28")
        self.period = {
            "accn": ORIGINAL,
            "filed": "2024-08-28",
            "form": "10-Q",
            "fy": 2025,
            "fp": "Q2",
            "start": "2024-04-29",
            "end": "2024-07-28",
            "val": 2.18,
        }
        self.facts = {
            "cik": 1234,
            "facts": {
                "us-gaap": {
                    "EarningsPerShareDiluted": {
                        "units": {
                            "USD/shares": [
                                self.period,
                                {**self.period, "start": "2024-01-29", "val": 7},
                                {**self.period, "start": "2024-05-01", "val": 11},
                                {
                                    **self.period,
                                    "start": "2023-05-01",
                                    "end": "2023-07-30",
                                    "val": 19,
                                },
                                {
                                    **self.period,
                                    "accn": AMENDED,
                                    "filed": "2024-09-30",
                                    "form": "10-Q/A",
                                    "val": 3.5,
                                },
                            ]
                        }
                    },
                    "Assets": {
                        "units": {
                            "USD": [
                                {
                                    k: v
                                    for k, v in {**self.period, "val": 9_000}.items()
                                    if k != "start"
                                }
                            ]
                        }
                    },
                }
            },
        }
        self.submissions = {
            "cik": "0000001234",
            "filings": {
                "recent": index([self.previous, self.current, self.amendment]),
                "files": [],
            },
        }
        self.calls = []

    def http(self, url, *, max_bytes):
        self.calls.append(url)
        if "/frames/" in url:
            q = url.split("/")[-1].split(".")[0]
            obj = {
                "tag": "OperatingIncomeLoss",
                "ccp": q,
                "data": [
                    {
                        "entityName": "Example Corp /NEW",
                        "cik": 1234,
                        "val": "FUTURE DIRECTORY VALUE",
                    }
                ],
            }
        elif "/companyfacts/" in url:
            obj = self.facts
        elif url.endswith("CIK0000001234.json"):
            obj = self.submissions
        elif url.endswith("CIK0000001234-submissions-001.json"):
            obj = index([self.previous])
        else:
            self.fail(f"Unexpected EDGAR lookup at {url}")
        return json.dumps(obj).encode()

    def rows(self, **kwargs):
        return [
            line
            for d in filing_quarters.quarterly_docs(
                self.http, "1234", (2025, 2), **kwargs
            )
            for line in d["blocks"]
        ]

    def test_quarter_flows_instant_balances_and_cutoff(self):
        rows = self.rows(cutoff="2024-09-05")
        self.assertEqual(len(rows), 2)
        self.assertTrue(
            any("2.18 USD/shares; period 2024-04-29 to 2024-07-28" in r for r in rows)
        )
        self.assertTrue(any("9000 USD; as of 2024-07-28" in r for r in rows))
        self.assertEqual(self.rows(cutoff="2024-08-27"), [])
        self.assertEqual(self.rows(cutoff="2024-09-05", ending="2024-07-31"), [])
        self.assertNotIn("3.5", str(rows))

    def test_amended_fact_shadows_only_the_replaced_original(self):
        rows = self.rows(cutoff="2024-10-01")
        self.assertEqual(len(rows), 2)
        self.assertTrue(any("3.5 USD/shares" in r and "10-Q/A" in r for r in rows))
        self.assertFalse(any("2.18" in r for r in rows))
        self.assertTrue(any("9000 USD" in r and "10-Q filed" in r for r in rows))
        amended = self.facts["facts"]["us-gaap"]["EarningsPerShareDiluted"]["units"][
            "USD/shares"
        ][-1]
        self.facts["facts"]["us-gaap"]["EarningsPerShareDiluted"]["units"][
            "USD/shares"
        ].append({**amended, "val": 10})
        self.assertEqual(len(self.rows(cutoff="2024-10-01")), 1)

    def test_frame_labels_or_metadata_after_cutoff_cannot_create_evidence(self):
        self.submissions["filings"]["recent"] = index([self.current])
        self.period["frame"] = "CY2024Q2"
        rows = self.rows(cutoff="2024-09-05")
        self.assertEqual(len(rows), 1)
        self.assertIn("Assets", rows[0])
        self.submissions["filings"]["recent"] = index(
            [(PREVIOUS, "2024-10-01", "10-Q", "2024-04-28"), self.current]
        )
        self.assertEqual(self.rows(cutoff="2024-09-05"), rows)
        self.submissions["filings"]["recent"] = index(
            [self.previous, (ORIGINAL, "2024-09-12", "10-Q", "2024-07-28")]
        )
        self.assertEqual(self.rows(cutoff="2024-09-05"), [])

    def test_archived_index_shard_restores_the_boundary_without_using_foreign_paths(
        self,
    ):
        self.submissions["filings"]["recent"] = index([self.current])
        shard = {
            "name": "CIK0000001234-submissions-001.json",
            "filingFrom": "2023-01-01",
            "filingTo": "2024-06-01",
        }
        self.submissions["filings"]["files"] = [
            {**shard, "name": "https://elsewhere.invalid/index.json"},
            shard,
        ]
        self.assertEqual(len(self.rows(cutoff="2024-09-05")), 2)
        self.assertTrue(self.calls[-1].endswith("/CIK0000001234-submissions-001.json"))

    def test_written_periods_and_entity_suffixes(self):
        for text in (
            "Q2 FY2025",
            "second fiscal quarter of 2025",
            "FY2025 Q2",
            "fiscal 2025 second quarter",
        ):
            self.assertEqual(issuer_releases.quarter(text), (2025, 2))
        for text, period in (
            ("quarter ended July 28, 2024", "2024-07-28"),
            ("quarter ended 28 July 2024", "2024-07-28"),
            ("quarter ending on 2024-07-28", "2024-07-28"),
            ("quarter ended July 2024", "2024-07"),
        ):
            self.assertEqual(issuer_releases.specified_ending(text), period)
        self.assertEqual(
            issuer_releases.frame_issuer(
                self.http, (2025, 2), ["Example"], date(2024, 9, 5)
            ),
            ("1234", "Example"),
        )

    def test_gateway_delivers_only_the_requested_period_and_reuses_directory_bytes(
        self,
    ):
        task = Task(
            "What were Example’s diluted earnings per share for Q1 FY2025?",
            "2024-09-05",
        )
        job = Search(
            query="What were earnings and assets in Q2 FY2025?",
            titles=["Example"],
            filing_terms="",
        )
        with tempfile.TemporaryDirectory() as temp:
            g = PublicGateway(task, Path(temp), Path(temp), http=self.http)
            g.library = []
            with (
                patch.object(
                    g,
                    "_archive_search",
                    return_value={
                        "request": {"max_date": task.cutoff},
                        "sources": [],
                        "service_failures": {},
                    },
                ),
                patch.object(
                    g,
                    "_publisher_record",
                    return_value={"entries": [], "lookups": {}, "failures": {}},
                ),
            ):
                evidence = g([job], task.cutoff)
                count = len(self.calls)
                self.assertEqual(evidence, g([job], task.cutoff))
                self.assertEqual(len(self.calls), count)
        self.assertEqual(len(evidence), 2)
        self.assertTrue(
            all(
                p.available <= task.cutoff
                and ORIGINAL in p.edition
                and "2024-07-28" in p.locator
                for p in evidence
            )
        )
        self.assertNotIn("FUTURE DIRECTORY VALUE", str(evidence))

    def test_planned_document_titles_resolve_only_complete_unambiguous_issuers(self):
        frame = json.dumps(
            {
                "ccp": "CY2024Q2",
                "tag": "OperatingIncomeLoss",
                "data": [
                    {"entityName": "Example Corp", "cik": 1234},
                    {"entityName": "Another Corp", "cik": 9876},
                ],
            }
        ).encode()

        def directory(url, *, max_bytes):
            return frame

        query = ((2024, 2), date(2024, 9, 5))
        for title in (
            "Example Reports Q2 Fiscal 2024 Results",
            "Example Q2 Earnings Call",
        ):
            self.assertEqual(
                issuer_releases.frame_issuer(directory, query[0], [title], query[1]),
                ("1234", "Example"),
            )
        self.assertIsNone(
            issuer_releases.frame_issuer(
                directory, query[0], ["Example Labs Q2 Earnings Call"], query[1]
            )
        )
        self.assertIsNone(
            issuer_releases.frame_issuer(
                directory,
                query[0],
                ["Example Reports Q2 Results", "Another Reports Q2 Results"],
                query[1],
            )
        )
