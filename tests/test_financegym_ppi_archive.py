"""Offline controls for the BLS producer-price series and dated sector rows."""

from dataclasses import replace
from datetime import date
from unittest import TestCase

from evaluations.financegym_v2 import evidence, gateway
from evaluations.financegym_v2 import publisher_search as ps
from tests.test_financegym_cpi_archive import sample_pdf

Q = "What drove March 2023 US producer prices? Will demand weaken?"
DAY = "2023-04-13"
URL = "https://www.bls.gov/news.release/archives/ppi_04132023.pdf"
HEADER = (
    "Transmission of material in this release is embargoed until USDL 23-0123 "
    "8:30 a.m. (ET) Thursday, April 13, 2023 Technical information: support www.bls.gov/ppi "
    "Media contact: Office PRODUCER PRICE INDEXES - MARCH 2023 "
    "The Producer Price Index for final demand rose 0.2 percent in March, "
    "seasonally adjusted, the U.S. Bureau of Labor Statistics reported today."
)


class ProducerPrices(TestCase):
    def test_discovery_and_strict_admission(self):
        self.assertIn((ps.LABOUR, ps.PPI_PATH), ps.routes(Q))
        leads = ps.calendar_urls(ps.LABOUR, Q, date.fromisoformat(DAY))
        self.assertIn(URL, leads)
        self.assertLessEqual(len(leads), 6)
        self.assertTrue(all(ps.ppi_lead(u, DAY) for u in leads))
        self.assertFalse(ps.ppi_period(Q.replace("US", "UK"), DAY))
        self.assertFalse(ps.ppi_period(Q.replace("March", "April"), DAY))
        self.assertIsNone(gateway.direct_edition(URL, DAY))
        for bad in (URL + "?x", URL.replace("www.", "x."), URL.replace("ppi_", "cpi_")):
            self.assertIsNone(ps.ppi_lead(bad, DAY))
        for before, after in (
            ("April 13", "April 12"),
            ("Thursday", "Friday"),
            ("MARCH", "FEBRUARY"),
            ("in March", "in January"),
            ("seasonally adjusted", "not seasonally adjusted"),
            ("final demand", "intermediate demand"),
            ("embargoed until", "scheduled for"),
        ):
            self.assertIsNone(
                ps.macro_edition(
                    URL, DAY, date.fromisoformat(DAY), HEADER.replace(before, after)
                )
            )

    def test_pdf_witnesses_metadata_and_month(self):
        raw = sample_pdf("D:20230412100000-04'00'", HEADER)
        row = gateway.direct_edition(URL, DAY, raw)
        self.assertIn("March 2023", row["title"])
        self.assertIsNone(gateway.direct_edition(URL, "2023-04-12", raw))
        row["sha256"] = evidence.digest(raw)
        [p] = evidence.pdf_passages(row, raw)
        text = "Final demand services: Prices rose 0.3 percent in March. Final demand goods: Prices rose 0.1 percent in March."
        other = replace(
            p, text=text, page_views=(text,), locator="p. 2", url=URL + "#page=2"
        )
        self.assertEqual(len(ps.ppi_passages([p, other], Q, DAY)), 3)
        self.assertFalse(ps.ppi_passages([p], Q.replace("March", "February"), DAY))
        self.assertFalse(ps.ppi_passages([replace(p, page_views=())], Q, DAY))
        with self.assertRaisesRegex(ValueError, "bytes have changed"):
            evidence.pdf_passages(row, raw + b"x")
        late = sample_pdf("D:20230414100000-04'00'", HEADER)
        with self.assertRaisesRegex(ValueError, "postdates availability"):
            evidence.pdf_passages({**row, "sha256": evidence.digest(late)}, late)
