import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from evaluations.financegym_v2 import gateway
from evaluations.financegym_v2 import statcan_accounts as accounts
from evaluations.financegym_v2.evidence import Passage, find_primary
from evaluations.financegym_v2.workflow import Task

QUESTION = "What changed in Canadian domestic demand compared with Q4 2024?"
END = date(2025, 6, 17)
URL = accounts.HOST + "/250530/dq250530a-eng.pdf"
HEADER = "Gross domestic product, income and expenditure, first quarter 2025"
SENTENCE = "In the first quarter, final domestic demand did not increase."
TABLE = """Table 2
Real gross domestic product by expenditure account, quarterly change – Seasonally adjusted
                                      Fourth quarter   First quarter    First quarter
                                                2024            2025             2025
                                      quarter-to-quarter % change   millions of dollars
Final consumption expenditure                    1.0             0.2           12,345
Final domestic demand                            1.3            -0.0           34,567"""


def passage(text, *, url=URL, page=1, kind="publisher_pdf"):
    return Passage(
        "Official release",
        f"{url}#page={page}",
        url,
        "Statistics Canada",
        "2025-05-30",
        kind,
        f"p. {page}",
        text,
        (text,) if page == 1 else (),
    )


class StatCanAccountsTests(unittest.TestCase):
    def test_supplement_does_not_displace_other_series_with_unrelated_pages(self):
        cover = passage(HEADER + ". " + SENTENCE)
        (table,) = accounts.demand_tables(TABLE)
        demand = passage(table, page=11, kind="publisher_table")
        pool = [cover, passage("The other industry's data.", page=4), demand]
        self.assertEqual(accounts.search_passages(pool), [cover, demand])

    def test_leads_respect_cutoff_year_boundary_and_the_named_quarter(self):
        self.assertTrue(accounts.relevant(QUESTION))
        self.assertFalse(accounts.relevant("What is US domestic demand?"))
        self.assertFalse(accounts.relevant("Explain Canadian labour productivity."))
        groups = dict(accounts.release_groups(QUESTION, END))
        self.assertEqual(set(groups), {(2025, 1), (2024, 4)})
        self.assertEqual(groups[(2025, 1)][0], URL)
        early = date(2025, 5, 29)
        leads = accounts.release_groups(QUESTION, early)
        self.assertEqual(len(leads), 2)
        self.assertTrue(
            all(
                gateway.direct_edition(u, str(early)) for _, urls in leads for u in urls
            )
        )
        self.assertNotIn(URL, [u for _, urls in leads for u in urls])
        self.assertEqual(
            accounts.release_groups(QUESTION, date(2025, 1, 3))[0][0], (2024, 3)
        )

    def test_witnesses_keep_period_units_page_and_source_only_once(self):
        (table,) = accounts.demand_tables(TABLE)
        self.assertNotIn("Final consumption expenditure", table)
        for field in (
            "quarter-to-quarter % change",
            "millions of dollars",
            "Fourth quarter",
            "2024",
            "1.3",
            "-0.0",
            "34,567",
        ):
            self.assertIn(field, table)
        cover = passage(HEADER + ". " + SENTENCE)
        row = passage(table, page=11, kind="publisher_table")
        result = find_primary({}, [row, cover], QUESTION, str(END))
        self.assertEqual(
            [(p.text, p.url) for p in result.values()],
            [(SENTENCE, URL + "#page=1"), (table, URL + "#page=11")],
        )
        self.assertEqual(
            [
                p.text
                for p in find_primary(
                    {"P1": cover}, [row, cover], QUESTION, str(END)
                ).values()
            ],
            [table],
        )
        self.assertEqual(accounts.selected([cover, row], QUESTION, END, 15), [])
        self.assertEqual(
            list(
                accounts.demand_tables(
                    TABLE.replace("quarterly change", "annualized change")
                )
            ),
            [],
        )

    def test_rejects_unrelated_edition_and_wrong_period_even_if_the_words_match(self):
        for header in (
            HEADER.replace("first", "second"),
            "Gross domestic product by industry, March 2025",
            "Retail trade. " + HEADER,
        ):
            self.assertEqual(
                accounts.selected(
                    [passage(header + ". " + SENTENCE)], QUESTION, END, 900
                ),
                [],
            )
        wrong = passage(HEADER + ". " + SENTENCE, url=URL.replace("www150.", "fake."))
        self.assertEqual(accounts.selected([wrong], QUESTION, END, 900), [])
        self.assertEqual(
            accounts.selected(
                [passage(HEADER + ". " + SENTENCE)], QUESTION, date(2025, 5, 29), 900
            ),
            [],
        )

    def test_gateway_reuses_verified_edition_and_rechecks_disk_provenance(self):
        raw = b"%PDF-verified-by-pdf-reader-in-integration"
        cover = passage(HEADER + ". " + SENTENCE)
        task = Task("What is the outlook for Canadian domestic demand?", str(END))
        with (
            TemporaryDirectory() as tmp,
            patch.object(gateway, "pdf_passages", return_value=[cover]) as reader,
        ):
            net = Mock(return_value=raw)
            gate = gateway.PublicGateway(task, tmp, None, http=net)
            gate.library = []
            gate._archive_search = Mock(
                return_value={
                    "sources": [],
                    "request": {"max_date": str(END)},
                    "service_failures": {},
                }
            )
            gate._publisher_record = Mock(
                return_value={"entries": [], "failures": {}, "lookups": {}}
            )
            gate._quarterly_filing = Mock(return_value=[])
            job = Mock(query="Canadian household demand", titles=[], filing_terms=[])
            for _ in range(2):
                self.assertIn(cover, gate([job], str(END)))
            net.assert_called_once_with(URL, max_bytes=3_000_000)
            copied = gateway.PublicGateway(
                task, tmp, None, http=Mock(side_effect=AssertionError)
            )
            self.assertEqual(copied._accounts(str(END))[0], [cover])
            self.assertGreaterEqual(reader.call_count, 2)
            manifest = next(Path(tmp).glob("statcan-accounts-*.json"))
            row = json.loads(manifest.read_bytes())
            row["publisher"] = "Someone else"
            manifest.write_text(json.dumps(row))
            with self.assertRaisesRegex(ValueError, "provenance"):
                gateway.PublicGateway(task, tmp, None, http=net)._accounts(str(END))
