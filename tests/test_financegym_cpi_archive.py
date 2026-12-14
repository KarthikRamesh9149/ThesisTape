"""Offline checks for US CPI vintages and seasonally adjusted monthly evidence."""

from dataclasses import replace
from datetime import date
from io import BytesIO
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from evaluations.financegym_v2 import evidence, gateway
from evaluations.financegym_v2 import publisher_search as ps

QUESTION = "How did US consumer prices change in September 2023? Will CPI-U rise faster in October?"
URL = "https://www.bls.gov/news.release/archives/cpi_10122023.pdf"
DAY = "2023-10-12"
LEAD = date.fromisoformat(DAY)
HEADER = (
    "This release is embargoed until 8:30 a.m. (ET) Thursday, October 12, 2023 "
    "CONSUMER PRICE INDEX - SEPTEMBER 2023 "
    "The Consumer Price Index for All Urban Consumers (CPI-U) rose "
    "0.4 percent in September on a seasonally adjusted basis."
)


def sample_pdf(modified):
    writer = PdfWriter()
    page = writer.add_blank_page(width=800, height=400)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    content = DecodedStreamObject()
    content.set_data(f"BT /F1 5 Tf 5 300 Td ({HEADER}) Tj ET".encode())
    page[NameObject("/Contents")] = content
    writer.add_metadata({"/ModDate": modified})
    data = BytesIO()
    writer.write(data)
    return data.getvalue()


class CPIArchives(TestCase):
    def test_bounded_discovery_uses_reference_month_and_never_probes_future(self):
        for q in (QUESTION, "BLS CPI in September 2023", "September 2023 U.S. CPI"):
            self.assertIn((ps.LABOUR, ps.CPI_PATH), ps.routes(q))
            urls = ps.calendar_urls(ps.LABOUR, q, LEAD)
            self.assertIn(URL, urls)
            self.assertLessEqual(len(urls), 6)
            self.assertTrue(all(ps.macro_lead(u, DAY) for u in urls))
        for q in (
            "What does Canadian CPI tell us about inflation?",
            "UK consumer prices",
            "US payrolls",
            "German CPI",
            "US CPI-W",
            "US C-CPI-U",
        ):
            self.assertNotIn((ps.LABOUR, ps.CPI_PATH), ps.routes(q))
        self.assertNotIn(URL, ps.calendar_urls(ps.LABOUR, QUESTION, date(2023, 10, 11)))
        self.assertFalse(ps.calendar_urls(ps.LABOUR, "US CPI for October 2023", LEAD))
        urls = ps.calendar_urls(ps.LABOUR, "December 2022 CPI-U", date(2023, 1, 18))
        self.assertTrue(urls)
        self.assertTrue(all("/cpi_01" in u and u.endswith("2023.pdf") for u in urls))

    def test_publication_date_reference_period_series_and_adjustment_all_match(self):
        self.assertEqual(ps.macro_lead(URL, DAY), LEAD)
        self.assertIsNone(gateway.direct_edition(URL, DAY))
        self.assertIsNone(ps.macro_lead(URL, "2023-10-11"))
        for wrong in (
            URL.replace("https", "http"),
            URL.replace("www.bls.gov", "www.bls.gov.invalid"),
            URL.replace("10122023", "11122023"),
            URL.replace("10122023", "10322023"),
            URL.replace("cpi_", "ppi_"),
            URL + "?edition=1",
            URL + "#page=1",
        ):
            self.assertIsNone(ps.macro_lead(wrong, DAY))
        row = ps.macro_edition(URL, DAY, LEAD, HEADER.replace("Consumer", "C onsumer"))
        self.assertIn("September 2023", row["title"])
        self.assertEqual(row["available"], DAY)
        for bad in (
            HEADER.replace("October 12", "October 11"),
            HEADER.replace("embargoed until", "next release"),
            HEADER.replace("SEPTEMBER", "AUGUST"),
            HEADER.replace("in September", "in August"),
            HEADER.replace("2023 The", "2022 The"),
            HEADER.replace("CPI-U", "CPI-W"),
            HEADER.replace("seasonally adjusted", "seasonally unadjusted"),
            HEADER.replace("seasonally adjusted", "not seasonally adjusted"),
            HEADER.replace("CONSUMER PRICE INDEX", "THE EMPLOYMENT SITUATION"),
        ):
            self.assertIsNone(ps.macro_edition(URL, DAY, LEAD, bad), bad)
        self.assertIsNone(ps.macro_edition(URL, "2023-10-11", LEAD, HEADER))
        self.assertIsNone(
            ps.macro_edition(URL.replace("cpi_", "empsit_"), DAY, LEAD, HEADER)
        )

    def test_gateway_reuses_verified_pdf_after_bounded_calendar_search(self):
        queries = []

        def fetch(url, **limits):
            queries.append(url)
            self.assertEqual(url, URL)
            return sample_pdf("D:20231011121000-04'00'")

        with (
            TemporaryDirectory() as directory,
            patch.object(gateway, "candidates", return_value=[]),
        ):
            task = SimpleNamespace(question=QUESTION, cutoff=DAY)
            reader = gateway.PublicGateway(task, directory, None, http=fetch)
            job = SimpleNamespace(query="September 2023 CPI-U shelter and energy")
            for _ in range(2):
                record = reader._publisher_record(job, {"sources": []}, DAY)
                self.assertEqual(len(record["entries"]), 1)
                [row] = record["entries"]
                self.assertEqual(row["url"], URL)
                self.assertTrue(reader._saved_pdf(row, DAY))
            self.assertEqual(queries, [URL])

    def test_real_pdf_pipeline_rejects_later_metadata_and_changed_bytes(self):
        raw = sample_pdf("D:20231011121000-04'00'")
        row = gateway.direct_edition(URL, DAY, raw)
        self.assertEqual(row["date"], DAY)
        row["sha256"] = evidence.digest(raw)
        passages = evidence.pdf_passages(row, raw)
        self.assertTrue(ps.substantive(ps.LABOUR, QUESTION, passages))
        self.assertFalse(ps.substantive(ps.LABOUR, "US CPI August 2023", passages))
        with self.assertRaisesRegex(ValueError, "bytes have changed"):
            evidence.pdf_passages(row, raw + b"x")
        late = sample_pdf("D:20231013121000-04'00'")
        with self.assertRaisesRegex(ValueError, "postdates availability"):
            evidence.pdf_passages({**row, "sha256": evidence.digest(late)}, late)

    def test_monthly_context_keeps_the_same_edition_and_limits(self):
        def passage(text, number):
            return evidence.Passage(
                "CPI",
                URL + f"#page={number}",
                URL,
                "Bureau of Labor Statistics",
                DAY,
                "publisher_pdf",
                f"p. {number}",
                text,
            )

        cover = passage(HEADER, 1)
        energy = passage("The energy index rose 1.5 percent in September.", 3)
        shelter = passage("The shelter index increased 0.6 percent in September.", 3)
        core = passage(
            "The index for all items less food and energy rose 0.3 percent in September.",
            1,
        )
        wrong = [
            passage("The energy index fell 0.5 percent over the past 12 months.", 1),
            passage("The shelter index increased 0.3 percent in August.", 3),
            replace(energy, available="2023-10-13"),
            replace(shelter, edition=URL.replace("cpi_", "empsit_")),
            replace(core, kind="wayback"),
        ]
        rows = [*wrong, energy, shelter, core, cover]

        def selected(question=QUESTION, end=DAY, initial=None, limit=3600):
            return list(ps.macro_context(rows, question, end, initial or {}, limit))

        self.assertEqual(selected(), [cover, shelter, energy, core])
        self.assertEqual(selected(initial={"P1": cover, "P2": core}), [shelter, energy])
        self.assertEqual(selected(limit=len(cover.text)), [cover])
        self.assertFalse(selected(limit=len(cover.text) - 1))
        self.assertFalse(selected(end="2023-10-11"))
        self.assertFalse(selected("US CPI for August 2023"))
        self.assertFalse(selected("US employment report and payrolls"))
        self.assertFalse(selected("September 2023 Canadian CPI"))
        rows.remove(cover)
        self.assertFalse(selected())
