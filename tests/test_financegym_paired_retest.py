"""Regression checks for the two point-in-time development pairs."""

import json
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from pypdf.errors import PdfStreamError

from evaluations.financegym_v2 import gateway, issuer_events, publisher_search
from evaluations.financegym_v2.evidence import Passage, find_primary
from evaluations.financegym_v2.workflow import Task
from scripts import research_desk_agent as core
from scripts.temporal_web import article

DATE = "2024-05-18"
HOUSING = "Compare US housing starts and building permits in April 2024."
URL = "https://www.census.gov/construction/nrc/pdf/newresconst_202404.pdf"
HEADER = (
    "FOR RELEASE AT 8:30 AM EDT, THURSDAY, MAY 16, 2024 "
    "MONTHLY NEW RESIDENTIAL CONSTRUCTION, APRIL 2024 "
    "Release Number: CB24-70 May 16, 2024 – The U.S. Census Bureau and the U.S. Department "
    "of Housing and Urban Development jointly announced new residential construction data."
)


class ArchiveIsolationTests(TestCase):
    def test_broken_capture_cannot_erase_eligible_neighbour(self):
        bad = "https://example.org/report.pdf"
        good = "https://example.org/operating-results"
        broken = b"%PDF-1.7\n1 0 obj\n"
        with self.assertRaises(PdfStreamError):
            article(broken)
        calls = []

        def fetch(url, **_):
            calls.append(url)
            u = urlsplit(url)
            if u.hostname == "lite.duckduckgo.com":
                return "".join(
                    f'<a class="result-link" href="{x}">Hidden title</a>'
                    for x in (bad, good)
                ).encode()
            if u.hostname == "archive.org":
                link = parse_qs(u.query)["url"][0]
                return json.dumps(
                    {
                        "archived_snapshots": {
                            "closest": {
                                "status": "200",
                                "available": True,
                                "timestamp": "20240517120000",
                                "url": "https://web.archive.org/web/20240517120000/"
                                + link,
                            }
                        }
                    }
                ).encode()
            if url.endswith(bad):
                return broken
            if url.endswith(good):
                return b"<title>Operating results</title><p>Sales and operating profit advanced during the company's first quarter.</p>"
            self.fail("Unexpected network request")

        job = core.Search(
            query="company sales and operating profit", titles=[], filing_terms=""
        )
        with TemporaryDirectory() as d:
            folder = Path(d)
            target = gateway.PublicGateway(
                Task(job.query, DATE), folder, folder, http=fetch
            )
            found = target._archive_search(job, DATE)
            self.assertEqual(len(found["sources"]), 1)
            self.assertIn("operating profit", str(found["sources"]))
            self.assertNotIn(bad, str(found))
            self.assertNotIn("Hidden title", str(found))
            self.assertIn("UnreadableArchivePDF", found["service_failures"].values())
            self.assertEqual(sum(url.endswith("id_/" + bad) for url in calls), 1)
            self.assertEqual(target._archive_search(job, DATE), found)
            self.assertEqual(sum(url.endswith("id_/" + bad) for url in calls), 1)

    def test_programming_errors_are_not_source_errors(self):
        route = gateway.PublicGateway(
            Task("What changed in operating income?", DATE), Path("."), None
        )
        job = core.Search(query="company operating income", titles=[], filing_terms="")
        with (
            patch.object(
                route.archive, "search", side_effect=AssertionError("unexpected")
            ),
            self.assertRaises(AssertionError),
        ):
            route._archive_search(job, DATE)


class MonthlyConstructionTests(TestCase):
    def test_calendar_uses_report_month_and_published_day(self):
        routes = publisher_search.routes(HOUSING)
        self.assertIn(("www.census.gov", "/construction/nrc/pdf/"), routes)
        self.assertNotIn(
            ("www.census.gov", "/construction/nrc/pdf/"),
            publisher_search.routes("Canadian housing starts"),
        )
        self.assertEqual(
            publisher_search.calendar_urls(
                "www.census.gov", HOUSING, date.fromisoformat(DATE)
            )[0],
            URL,
        )
        ref = publisher_search.macro_lead(URL, DATE)
        self.assertEqual(ref, date(2024, 4, 1))
        self.assertEqual(
            publisher_search.macro_edition(URL, DATE, ref, HEADER)["available"],
            "2024-05-16",
        )
        for bad, when in (
            (HEADER, "2024-05-15"),
            (HEADER.replace("APRIL", "MARCH"), DATE),
            (HEADER.replace("FOR RELEASE AT", "NEXT RELEASE AT"), DATE),
            (HEADER.replace("May 16, 2024", "May 15, 2024"), DATE),
        ):
            self.assertIsNone(publisher_search.macro_edition(URL, when, ref, bad))
        for edited in (
            URL + "?copy=1",
            URL.replace("census.gov", "census.gov.invalid"),
            URL.replace("202404", "202413"),
            URL.replace("202404", "202405"),
        ):
            self.assertIsNone(publisher_search.macro_lead(edited, DATE))

    def test_find_both_headline_changes_without_later_revision(self):
        def page(text, available="2024-05-16"):
            return Passage(
                "Census",
                URL + "#page=1",
                URL,
                "U.S. Census Bureau",
                available,
                "publisher_pdf",
                "p. 1",
                text,
            )

        a = page(
            "Building Permits Privately-owned housing units authorized by building permits increased 4.0 percent."
        )
        b = page(
            "Housing Starts Privately-owned housing starts rose 12.0 percent (±8.0 percent)."
        )
        later = page(
            "Housing Starts Privately-owned housing starts revised 3.0 percent.",
            "2024-06-20",
        )
        self.assertEqual(
            set(find_primary({}, [later, b, a], HOUSING, DATE).values()), {a, b}
        )
        self.assertFalse(find_primary({}, [a, b], HOUSING, "2024-05-15"))


def statement(rows):
    return (
        "<p>Condensed Consolidated Statements of Operations (Unaudited)</p><table>"
        + "".join("<tr><td>" + r + "</td></tr>" for r in rows)
        + "</table>"
    )


ROWS = [
    "Three Months Ended Six Months Ended",
    "March 31, March 31,",
    "(in millions, except per share data) 2024 2023 $ Change % Change 2024 2023 $ Change % Change",
    "Operating Revenue:",
    "Subscriptions $ 4,100 $ 3,200 $ 900 28% $ 7,200 $ 5,100 $ 2,100 41%",
    "Licences 600 700 (100 ) (14)% 900 950 (50 ) (5)%",
    "Total operating revenue 4,700 3,900 800 21% 8,100 6,050 2,050 34%",
    "Operating Expense:",
    "Personnel 500 400 100 25% 900 690 210 30%",
    "Other 200 250 (50 ) (20)% 540 530 10 2%",
    "Total operating expense 700 650 50 8% 1,440 1,220 220 18%",
    "Operating Income 4,000 3,250 750 23% 6,660 4,830 1,830 38%",
]
QUESTION = "Compare subscriptions, operating income and total operating revenue in the reported quarter."


class OperatingStatementTests(TestCase):
    def test_misaligned_columns_cannot_assign_monetary_units(self):
        section = issuer_events.statement_sections(statement(ROWS), QUESTION)[0]
        for original, edited in (
            ("$ Change % Change", "% Change $ Change"),
            ("March 31,", "March 32,"),
            ("3,200", "3,200%"),
            ("3,200", "3,20"),
            ("Subscriptions", "Subscriptions per share"),
            ("Subscriptions", "Units sold"),
        ):
            p = {
                "kind": issuer_events.KIND,
                "locator": "EX-99 statement B",
                "text": section.replace(original, edited),
            }
            with self.subTest(edit=edited):
                self.assertIsNone(issuer_events.statement_basis(p, "4,100"))

    def test_keep_complete_multi_period_bridge_with_inline_scale(self):
        sections = issuer_events.statement_sections(statement(ROWS), QUESTION)
        self.assertEqual(len(sections), 1)
        self.assertIn(" | ".join(ROWS), sections[0])
        p = {
            "kind": issuer_events.KIND,
            "locator": "EX-99 statement A",
            "text": sections[0],
        }
        for value in ("4,100", "$ 3,200", "4,700", "3,250"):
            self.assertEqual(issuer_events.statement_basis(p, value)[1], "millions")
        for wrong in (
            "2024",
            "31",
            "28",
            "100",
            "(100)",
            "750",
            "2,100",
            "1,830",
            "23%",
        ):
            self.assertIsNone(issuer_events.statement_basis(p, wrong))
        # A parenthesised level can have a scale. A parenthesised change cannot.
        loss = {**p, "text": sections[0].replace("Licences 600", "Licences (600 )")}
        self.assertEqual(issuer_events.statement_basis(loss, "(600)")[1], "millions")
        self.assertIsNone(issuer_events.statement_basis(loss, "600"))
        for bad in (
            ROWS[:2] + ROWS[3:],
            ROWS[:-1] + ["Net Income 92 23 69 300%"],
            [ROWS[0], "Other", *ROWS[2:]],
        ):
            self.assertEqual(
                issuer_events.statement_sections(statement(bad), QUESTION), []
            )
        self.assertFalse(
            issuer_events.statement_sections(statement(ROWS), QUESTION, inline=False)
        )
