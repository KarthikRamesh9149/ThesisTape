"""Counterexamples to issuer release, period and sentence attribution rules."""

import json
import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from evaluations.financegym_v2 import issuer_events as events
from evaluations.financegym_v2 import ownership, statcan_cpi, web_session
from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evidence import Passage, find_primary
from scripts.disney_hulu_case import CaseError

ROW = [
    "701",
    "0000000701-23-000123",
    "8-K",
    "2023-05-09",
    "2023-05-09T21:00:00Z",
    "q.htm",
    "2.02,9.01",
]
DAY = "2023-05-10"
QUESTION = "What do Acorn's earnings say about traffic and comparable sales?"
PARENT = b"""<body><ix:nonnumeric name="dei:EntityCentralIndexKey">0000701</ix:nonnumeric>
<ix:nonnumeric name="dei:DocumentType">8-K</ix:nonnumeric>
<ix:nonnumeric name="dei:EntityRegistrantName">Acorn Corp</ix:nonnumeric>
<a href="../../x.htm">News release</a><a href="https://example.org/ex.htm">Earnings release</a>
<a href="x.htm">Quarterly <b>earnings release</b></a>
<a href="other.htm">Presentation</a></body>"""
EXHIBIT = b"""<DOCUMENT>
<TYPE>EX-99.1
<SEQUENCE>2
<FILENAME>x.htm
<TEXT><html><body>
<p>Acorn's comparable sales declined by 1.1 percent in the first quarter.</p>
<table><tr><td>Comparable sales</td><td>March 2023</td><td>March 2022</td></tr>
<tr><td>Comparable sales</td><td>(1.1)%</td><td>1.2%</td></tr>
<tr><td>Number of transactions</td><td>(1.0)</td><td>0.1</td></tr></table>
<table><tr><td>&bull;</td><td>Expected expense synergies of $100 million from joint purchasing.</td></tr></table>
</body></html></TEXT></DOCUMENT>"""


def registry(row):
    return json.dumps(
        {
            "cik": row[0],
            "filings": {
                "recent": {k: [v] for k, v in zip(events.FIELDS, row[1:], strict=True)}
            },
        }
    ).encode()


class Release(unittest.TestCase):
    def test_linked_exhibit_only_with_full_basis_and_loss(self):
        root = events.identity(ROW, DAY)[0]
        pages = {
            ownership.SUBMISSIONS + "CIK0000000701.json": registry(ROW),
            root + "q.htm": PARENT,
            root + "x.htm": EXHIBIT,
        }

        def http(url, *, max_bytes):
            self.assertLess(len(pages[url]), max_bytes)
            return pages[url]

        with TemporaryDirectory() as d:
            path = Path(d)
            items, receipt = events.search("701", QUESTION, DAY, http, http, path)
            chosen = find_primary({}, items, QUESTION, DAY)
            table = next(p for p in chosen.values() if " table " in p.locator)
            self.assertIn("March 2023 March 2022", table.text)
            self.assertIn("Number of transactions (1.0) 0.1", table.text)
            self.assertEqual(table.edition, root + "x.htm")
            envelope = {
                "passages": [p.public() for p in items],
                "search_health": [receipt],
            }
            self.assertEqual(
                web_session.restore_passages(envelope, DAY, path, QUESTION), items
            )
            for altered in [
                items[:-1],
                [*items, replace(table, text=table.text.replace("(1.0)", "1.0"))],
            ]:
                with self.assertRaises(CaseError):
                    events.verify(altered, [receipt], DAY, path, QUESTION)
            for slot in (1, 3):
                file = events.original(path, receipt["originals"][0][slot])
                raw = file.read_bytes()
                file.write_bytes(raw + b" ")
                with self.assertRaises(CaseError):
                    events.verify(items, [receipt], DAY, path, QUESTION)
                file.write_bytes(raw)

    def test_issuer_date_and_filename_are_independent_checks(self):
        self.assertEqual(events.announcements(PARENT, ROW), ["x.htm"])
        for row in [
            ROW[:4] + ["2023-05-11T00:30:00+00:00"] + ROW[5:],
            ROW[:4] + ["2023-05-09T12:00:00"] + ROW[5:],
            ROW[:5] + ["../q.htm", ROW[-1]],
        ]:
            self.assertEqual(events.recent(registry(row), "701", DAY, QUESTION), [])
        for parent, child, name in [
            (PARENT.replace(b"0701", b"0731"), EXHIBIT, "x.htm"),
            (PARENT, EXHIBIT, "other.htm"),
            (PARENT, EXHIBIT.replace(b"x.htm", b"y.htm"), "x.htm"),
            (PARENT, EXHIBIT.replace(b"99.1", b"10.1"), "x.htm"),
            (PARENT, EXHIBIT[:-24], "x.htm"),
        ]:
            with self.assertRaises(ValueError):
                events.excerpts(child, parent, ROW, DAY, name, QUESTION)
        self.assertEqual(
            events.excerpts(
                EXHIBIT, PARENT, ROW, DAY, "x.htm", "Somebody else's earnings"
            ),
            [],
        )
        got = events.excerpts(
            EXHIBIT, PARENT, ROW, DAY, "x.htm", "What does the Acorn merger save?"
        )
        self.assertTrue(any("expense synergies" in p.text for p in got))

    def test_vintage_requires_its_own_cover(self):
        q = "Canada February 2024 inflation shelter energy"
        end = date(2024, 3, 20)
        [(period, urls)] = statcan_cpi.release_groups(q, end)
        self.assertEqual(period, (2024, 2))
        self.assertTrue(
            all("2403" in u and int(u.split("/")[-2]) <= 240320 for u in urls)
        )
        self.assertEqual(statcan_cpi.release_groups(q, date(2024, 2, 28)), [])
        cover = Passage(
            "Index",
            urls[0] + "#page=1",
            urls[0],
            "Statistics Canada",
            "2024-03-19",
            "publisher_pdf",
            "p. 1",
            "ConsumerPriceIndex,February 2024",
        )
        page = "Consumer Price Index, major components and special aggregates, Canada – Not seasonally adjusted A B C % change Shelter 1 2 3 4 -1 9.1 Energy3 1 2 3 4 5 6"
        table = replace(cover, locator="p. 5", page_views=(page,), text="Shelter")
        self.assertEqual(statcan_cpi.cover_period([cover]), period)
        self.assertEqual(
            statcan_cpi.selected([cover, table], {}, q, end, 1000)[0].text, page
        )
        for wrong in [
            replace(cover, text="Consumer Price Index, March 2024"),
            replace(cover, available="2024-03-21"),
            replace(cover, text="Other release on Consumer Price Index, February 2024"),
        ]:
            self.assertFalse(statcan_cpi.selected([wrong, table], {}, q, end, 1000))
        self.assertFalse(statcan_cpi.selected([cover, table], {}, q, end, 20))

    def test_change_is_bound_to_its_own_measure(self):
        src = "Rent increased 6.5% year over year."
        c = w.Claim(
            mode="fact",
            text="Rent rose {{P1|6.5%}}. Food prices fell.",
            citations=[{"passage": "P1", "quote": src}],
        )
        w.check_comparable_claim(c, {"P1": [src]})
        c.text = "Rent fell {{P1|6.5%}}. Food prices rose."
        with self.assertRaisesRegex(ValueError, "Direction"):
            w.check_comparable_claim(c, {"P1": [src]})

    def test_verbatim_period_does_not_authorize_implied_year(self):
        text = "fourth quarter of fiscal 2023"
        self.assertTrue(w.COMPOUND_PERIOD.fullmatch(text))
        claim = w.Claim(
            mode="interpretation",
            text="In the {{Q|" + text + "}}, margin improved.",
            citations=[{"passage": "P1", "quote": "Gross margin improved."}],
        )
        p = {
            "P1": {
                "text": "Gross margin improved.",
                "edition": "https://example.org/x",
                "url": "https://example.org/x",
                "locator": "section",
                "available": DAY,
            }
        }
        task = w.Task("In the " + text + ", why did margin recover?", DAY)
        self.assertIn(text, w.compile_claim(claim, task, p, {})["text"])
        for other in [
            "fourth quarter of fiscal 2024",
            "fourth quarter of calendar 2023",
            "fiscal Q1 2024",
        ]:
            claim.text = "In the {{Q|" + other + "}}, margin improved."
            with self.assertRaises(ValueError):
                w.compile_claim(claim, task, p, {})

    def test_shared_percent_unit_requires_conserved_drivers(self):
        row = "Comparable sales change (3.0) % 2.0 %"
        units = "Number of transactions (1.0) 1.0"
        amount = "Average transaction amount (2.0) 1.0"
        source = {
            "kind": events.KIND,
            "locator": "EX-99 table · demo",
            "text": f"Sales September 2023 September 2022 | {row} | Drivers of change in comparable sales: | {units} | {amount}",
        }
        for literal in ["(1.0)", "(2.0)"]:
            self.assertEqual(
                events.driver_basis(source, literal, [row, units, amount]), row
            )
        for old, new in [
            ("2.0 %", "8.0 %"),
            ("Drivers of change", "Components"),
            ("2023", "this year"),
            ("amount", "cost"),
            (" %", " USD"),
        ]:
            altered = source["text"].replace(old, new)
            self.assertIsNone(
                events.driver_basis({**source, "text": altered}, "(1.0)", [altered])
            )
        self.assertIsNone(
            events.driver_basis(source, "1.0", [row, units.replace(" 1.0", "")])
        )
        self.assertIsNone(events.driver_basis(source, "(1.0)", [units, amount]))

    def test_statistical_release_change_column_cannot_be_mislabelled(self):
        hdr = "Relative importance1,2 July 2022 June 2023 July 2023 June to July 2023 July 2022 to July 2023 % (2002=100) % change"
        row = "Energy3 6.78 206.0 204.7 215.2 5.1 4.5"
        p = {
            "kind": "publisher_pdf",
            "edition": statcan_cpi.HOST + "/230815/dq230815a-eng.pdf",
            "text": "Consumer Price Index, major components and special aggregates, Canada – Not seasonally adjusted "
            + hdr
            + " "
            + row,
        }

        def check(
            literal="4.5",
            claim="Energy rose {{P1|4.5}}% year over year in July.",
            header=hdr,
        ):
            return statcan_cpi.annual_basis(
                {**p, "text": p["text"].replace(hdr, header)},
                "P1",
                literal,
                [header, row],
                claim,
            )

        self.assertEqual(check(), hdr)
        self.assertIsNone(
            check("5.1", "Energy rose {{P1|5.1}}% year over year in July.")
        )
        for bad in [
            "Energy rose {{P1|4.5}}% monthly in July.",
            "Energy rose {{P1|4.5}}% year over year in June.",
            "Food rose {{P1|4.5}}% year over year in July.",
        ]:
            self.assertIsNone(check(claim=bad))
        self.assertIsNone(check(header=hdr.replace("July 2022", "July 2021")))
        self.assertIsNone(check(header=hdr.replace("% change", "index level")))
        self.assertIsNone(
            statcan_cpi.annual_basis(
                {**p, "text": p["text"] + " 7.1"},
                "P1",
                "4.5",
                [hdr, row],
                "Energy rose {{P1|4.5}}% year over year in July.",
            )
        )

    def test_issuer_prefix_is_an_unverified_lead(self):
        hints = events.hints(
            ["Example Co Q3 earnings"],
            "In Another Corporation’s reporting quarter, did earnings rise?",
        )
        self.assertIn("Example Co", hints)
        self.assertIn("Another Corporation", hints)
