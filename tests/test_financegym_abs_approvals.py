"""Release-day national approval counts and strictly comparable month pairs."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from evaluations.financegym_v2 import evidence, gateway, web_session
from evaluations.financegym_v2 import publisher_search as ps
from evaluations.financegym_v2.workflow import Task
from scripts.disney_hulu_case import CaseError
from scripts.research_desk_agent import Search

QUESTION = "How did Australian dwelling approvals change from January to February 2023?"
CUTOFF = "2023-04-06"
MONTH = ps.approval_periods(QUESTION)[0]
URL = "https://web.archive.org/web/20230403050505/" + ps._approval_url(MONTH)


def table(caption, *rows):
    return (
        f"<table><caption>{caption}</caption>"
        + "".join(f"<tr><td>{row}</td></tr>" for row in rows)
        + "</table>"
    )


BODY = (
    "<head><title>Building Approvals, Australia, February 2023 | Australian Bureau of Statistics</title></head>"
    '<div>Reference period</div><div class="field__item">February 2023</div>'
    '<div>Released</div><div class="field__item">3/04/2023</div>'
    + table(
        "February key figures",
        "Feb 23 (no.) Monthly change (%) Yearly change (%)",
        "Seasonally adjusted",
        "Total dwelling units approved 1,200 20.0 -3.2",
        "Private sector houses 750 25.0 2.1",
        "Private sector dwellings excluding houses 400 25.0 -2.8",
        "Trend",
    )
    + table(
        "Dwelling units approved (a)",
        "Seasonally adjusted Trend",
        "Jan-23 1,000 989",
        "Feb-23 1,200 999",
    )
    + table(
        "Dwellings approved, by building type (a)",
        "Seasonally adjusted - Private sector houses (no.) Trend - Private sector houses (no.) "
        "Seasonally adjusted - Private sector dwellings excluding houses (no.) Trend - Private sector dwellings excluding houses (no.)",
        "Jan-23 600 550 320 311",
        "Feb-23 750 630 400 361",
    )
)


class ABSApprovals(TestCase):
    def test_dated_original_reused_and_replayed_by_hash(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            calls = []

            def fetch(url, **limits):
                calls.append(url)
                if url == URL.replace("/https:", "id_/https:"):
                    return BODY.encode()
                self.assertTrue(
                    url.startswith("https://archive.org/wayback/available?")
                )
                return b"{}"

            gw = gateway.PublicGateway(Task(QUESTION, CUTOFF), root, None, http=fetch)
            gw.library = []
            gw._read_archive(URL.replace("/https:", "id_/https:"))
            job = Search(
                query="Australian dwelling approvals", titles=[], filing_terms=""
            )
            archive = {
                "sources": [],
                "request": {"max_date": CUTOFF},
                "service_failures": {},
            }
            with (
                patch.object(gw, "_archive_search", return_value=archive),
                patch.object(gateway, "candidates", return_value=[]),
            ):
                rows = gw([job], CUTOFF)
            self.assertEqual(len(rows), 1)
            self.assertEqual(len(calls), 3)
            self.assertIn(
                "Jan-23 600 550 320 311 | Feb-23 750 630 400 361", rows[0].text
            )
            receipt = {"passages": [rows[0].public()], "search_health": gw.health}
            self.assertEqual(
                web_session.restore_passages(receipt, CUTOFF, root, QUESTION), rows
            )
            self.assertIn(
                rows[0], evidence.find_primary({}, rows, QUESTION, CUTOFF).values()
            )
            original = next(root.glob("abs-approvals-*.html"))
            original.write_bytes(BODY.encode() + b"x")
            with self.assertRaises(CaseError):
                web_session.restore_passages(receipt, CUTOFF, root, QUESTION)

    def test_wrong_source_period_basis_or_revised_capture_rejected(self):
        for old, new in (
            ("3/04/2023", "2/04/2023"),
            ("February 2023", "March 2023"),
            ("Seasonally adjusted Trend", "Trend Seasonally adjusted"),
            ("Feb-23 1,200", "Feb-23 1,201"),
            ("Jan-23", "Dec-22"),
            ("400 361", "361 400"),
            ("Yearly change", "Quarterly change"),
            ("Private sector houses", "All houses"),
        ):
            self.assertIsNone(
                ps.approval_passage(BODY.replace(old, new).encode(), URL, MONTH, CUTOFF)
            )
        for url in (
            URL + "?x",
            URL.replace("20230403", "20230404"),
            URL.replace("feb-2023", "jan-2023"),
        ):
            self.assertIsNone(ps.approval_passage(BODY.encode(), url, MONTH, CUTOFF))
        self.assertIsNone(ps.approval_passage(BODY.encode(), URL, MONTH, "2023-04-02"))
        self.assertFalse(
            ps.approval_periods(
                "How did Canadian building approvals change in February 2023?"
            )
        )

    def test_future_archive_lead_is_never_opened(self):
        import json

        calls = []

        def fetch(url, **limits):
            self.assertTrue(url.startswith("https://archive.org/"))
            calls.append(url)
            found = {
                "available": True,
                "status": "200",
                "timestamp": "20230407050505",
                "url": URL.replace("20230403", "20230407"),
            }
            return json.dumps({"archived_snapshots": {"closest": found}}).encode()

        with TemporaryDirectory() as folder:
            rows, _ = ps.approval_search(QUESTION, CUTOFF, {}, Path(folder), fetch)
        self.assertEqual(rows, [])
        self.assertLessEqual(len(calls), 4)
