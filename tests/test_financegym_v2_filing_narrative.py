import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

import test_financegym_v2_filing_quarters as filing_fixtures

from evaluations.financegym_v2 import filing_narrative
from evaluations.financegym_v2.gateway import PublicGateway
from evaluations.financegym_v2.workflow import Task
from scripts.research_desk_agent import Search

XML = b"""<html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"><body><ix:header>
<ix:nonNumeric name="dei:EntityCentralIndexKey">0000001234</ix:nonNumeric>
<ix:nonNumeric name="dei:DocumentType">10-Q</ix:nonNumeric>
<ix:nonNumeric name="dei:DocumentPeriodEndDate">July 28, 2024</ix:nonNumeric></ix:header>
<div>Item 2. Management's Discussion and Analysis of Financial Condition and Results of Operations</div>
<div>Three Months Ended July 28, 2024</div><p>Operating income growth reflected stronger subscription demand and lower fulfillment costs during the quarter.</p>
<div>Nine Months Ended July 28, 2024</div><p>Operating income growth reflected a debt retirement and asset disposal earlier in the fiscal year.</p>
<div>Three Months Ended July 28, 2024</div><p>Visible operations improved. <span aria-hidden="true">An invisible incorrect fact.</span>Subscription renewals contributed to the improvement in demand.</p>
<div>Item 3. Quantitative and Qualitative Disclosures About Market Risk</div>
<p>A later section mentioned a separate market risk that had no direct bearing on these financial results.</p></body></html>"""


class NarrativeTests(unittest.TestCase):
    def test_original_form_period_scope_and_visibility(self):
        rows = filing_narrative.verified_blocks(XML, "1234", "10-Q", "2024-07-28")
        self.assertEqual(len(rows), 2)
        joined = " ".join(rows)
        self.assertIn("lower fulfillment costs", joined)
        self.assertIn("Subscription renewals", joined)
        for text in ("debt retirement", "invisible", "separate market risk"):
            self.assertNotIn(text, joined)
        for cik, form, end in [
            ("1235", "10-Q", "2024-07-28"),
            ("1234", "10-Q/A", "2024-07-28"),
            ("1234", "10-Q", "2024-07-29"),
        ]:
            with self.assertRaises(ValueError):
                filing_narrative.verified_blocks(XML, cik, form, end)

    def test_gateway_keeps_financial_facts_and_rejects_unverified_original(self):
        for filename, raw, expected_html in [
            ("firm-20240728.htm", XML, True),
            (
                "firm-20240728.htm",
                XML.replace(b"July 28, 2024", b"June 28, 2024"),
                False,
            ),
            ("https://example.org/firm.htm", XML, False),
            ("../firm.htm", XML, False),
        ]:
            f = filing_fixtures.FilingQuarterTests()
            f.setUp()
            index = f.submissions["filings"]["recent"]
            index["primaryDocument"] = [filename] * len(index["form"])
            q = "Why did subscription demand and operating income change at Example in Q2 FY2025?"
            cutoff = "2024-09-05"

            def fetch(url, *, max_bytes, raw=raw, f=f):
                if url.startswith("https://www.sec.gov/Archives/"):
                    self.assertTrue(
                        url.endswith("/000000123424000010/firm-20240728.htm")
                    )
                    return raw
                return f.http(url, max_bytes=max_bytes)

            with TemporaryDirectory() as tmp:
                gateway = PublicGateway(
                    Task(q, cutoff), Path(tmp), Path(tmp), http=fetch
                )
                job = Search(query=q, titles=["Example"], filing_terms="")
                found = gateway._quarterly_filing(job, cutoff)
                self.assertTrue(any(p.kind == "sec_xbrl" for p in found))
                narrative = [p for p in found if p.kind == "sec_filing"]
                self.assertEqual(bool(narrative), expected_html)
                if expected_html:
                    self.assertTrue(
                        all(
                            p.available == "2024-08-28" and "#:~:text=" in p.url
                            for p in narrative
                        )
                    )
        never = Mock(side_effect=AssertionError("late edition reached transport"))
        self.assertEqual(
            filing_narrative.evidence(
                {
                    "available": "2024-09-06",
                    "proof": {
                        "form": "10-Q",
                        "primary_document": "ok.htm",
                        "cik": "1234",
                        "accession": "0000001234-24-000010",
                    },
                },
                never,
                q,
                q,
                cutoff,
            ),
            [],
        )
        never.assert_not_called()
