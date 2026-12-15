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
    def test_directory_initials_match_only_unambiguous_issuer(self):
        directory = {
            "0": {"cik_str": 701, "title": "ACORN D R INC /DE/", "ticker": "ZZZ"}
        }
        title = "D.R. Acorn"
        self.assertEqual(ownership.issuers(directory, [title], ""), [("701", [title])])
        self.assertEqual(ownership.issuers(directory, ["D.A. Acorn"], ""), [])
        directory["1"] = dict(directory["0"], cik_str=702, title="D R Acorn Inc")
        self.assertEqual(ownership.issuers(directory, [title], ""), [])

    def test_number_only_link_needs_unique_row_and_matching_exhibit(self):
        def parent(caption, other=b""):
            row = (
                b'<table><tr><td><a href="x.htm">99.1</a></td><td>'
                + caption
                + other
                + b"</td></tr></table>"
            )
            return PARENT.replace(
                b'<a href="x.htm">Quarterly <b>earnings release</b></a>', row
            )

        raw = parent(b"Press release dated May 9, 2023")
        self.assertEqual(events.announcements(raw, ROW, version=17), [])
        self.assertEqual(events.announcements(raw, ROW), ["x.htm"])
        self.assertTrue(events.excerpts(EXHIBIT, raw, ROW, DAY, "x.htm", QUESTION))
        with self.assertRaisesRegex(ValueError, "Exhibit number"):
            events.excerpts(
                EXHIBIT.replace(b"EX-99.1", b"EX-99.2"),
                raw,
                ROW,
                DAY,
                "x.htm",
                QUESTION,
            )
        for bad in [
            parent(b"Press release", b'<a href="y.htm">99.2</a>'),
            parent(b"Press release", b" 99.2"),
            parent(b"Slide deck with references to a press release"),
            parent(b"Presentation</td></tr><tr><td>News release"),
            raw.replace(b'"x.htm"', b'"../x.htm"'),
        ]:
            self.assertEqual(events.announcements(bad, ROW), [])
        pages = {"q.htm": raw, "x.htm": EXHIBIT}
        with TemporaryDirectory() as directory:
            out, status = events.search(
                "701",
                QUESTION,
                DAY,
                lambda *a, **kw: registry(ROW),
                lambda url, **kw: pages[url.split("/")[-1]],
                Path(directory),
            )
            self.assertTrue(out)
            self.assertEqual(status["statement_version"], 18)
            events.verify(out, [status], DAY, Path(directory), QUESTION)

    def test_operating_tables_keep_heading_scope_period_and_sales_pair(self):
        def table(head, rows):
            return (
                "<div>"
                + head
                + "</div><table>"
                + "".join("<tr><td>" + x + "</td></tr>" for x in rows)
                + "</table>"
            )

        items = [
            "Quarter ended March 31",
            "2023 2022",
            "Silver (millions of ounces)",
            "Production 44 41",
            "Sales 40 42",
            "Gold (thousands of ounces)",
            "Production 50 60",
            "Sales 42 53",
        ]
        q = "In Acorn's first quarter, how did gold production and sales compare?"

        def volumes(head, rows):
            return list(
                events.operating_volumes(events.Contents(table(head, rows)), [], q)
            )

        summary = "SUMMARY OPERATING DATA"
        self.assertEqual(volumes("Western operations", items), [])
        self.assertEqual(volumes(summary, items[:-1]), [])
        self.assertEqual(
            volumes(summary, items), [" | ".join([summary, *items[:2], *items[-3:]])]
        )
        homes = [
            "HOMES CLOSED",
            "Three months ended March 31, 2023",
            "2023 2022",
            "Homes Value Homes Value",
            "Western 8 70 9 80",
            "Total 10 96 11 99",
        ]
        doc = EXHIBIT.replace(b"</body>", table("", homes).encode() + b"</body>")
        q = "How do Acorn's first quarter home closings compare with the order backlog?"
        self.assertEqual(
            events.excerpts(
                doc, PARENT, ROW, DAY, "x.htm", q.replace("Acorn", "Birch")
            ),
            [],
        )
        self.assertTrue(events.relevant(q))
        current = events.excerpts(doc, PARENT, ROW, DAY, "x.htm", q)
        self.assertEqual(
            [p.text for p in current if " operating volumes " in p.locator],
            [" | ".join(homes)],
        )
        self.assertFalse(
            any(
                " operating volumes " in p.locator
                for p in events.excerpts(doc, PARENT, ROW, DAY, "x.htm", q, version=17)
            )
        )

    def test_bank_supplement_keeps_both_bases_and_rate_denominators(self):
        report = "Net interest income - reported $ 12,580 $ 11,075"
        adjusted = "Net interest income - managed basis $ 12,710 $ 11,200"
        head = ["QUARTERLY TRENDS", "(in millions, except rates) 3Q23 2Q23"]
        bridge = [report, "Fully taxable-equivalent adjustments 130 125", adjusted]
        yields = [
            "AVERAGE RATES (b)",
            "Deposits with banks 4.58 % 4.20 %",
            "Total interest-earning assets 5.32 5.01",
            "INTEREST-BEARING LIABILITIES",
            "Interest-bearing deposits 2.53 2.24",
        ]

        def table(rows):
            return (
                "<table>"
                + "".join("<tr><td>" + r + "</td></tr>" for r in rows)
                + "</table>"
            )

        html = table(head + bridge) + table(head + yields)
        q = "At Acorn's earnings, did reported net interest income rise as deposit costs increased?"
        doc = EXHIBIT.replace(b"</body>", html.encode() + b"</body>")
        old = events.excerpts(doc, PARENT, ROW, DAY, "x.htm", q, version=6)
        fresh = events.excerpts(doc, PARENT, ROW, DAY, "x.htm", q)
        rows = [p for p in fresh if p not in old]
        self.assertEqual(len(rows), 2)
        self.assertIn(" | ".join(bridge), rows[0].text)
        self.assertIn(" | ".join(yields), rows[1].text)
        self.assertEqual(
            set(rows), set(rows) & set(find_primary({}, fresh, q, DAY).values())
        )
        self.assertFalse(
            list(events.bank_sections(table(["3Q23 2Q23"] + bridge + yields)))
        )
        self.assertFalse(
            list(
                events.bank_sections(
                    table(head + bridge[:2]) + table(head + bridge[2:])
                )
            )
        )
        self.assertFalse(
            list(events.bank_sections(table(head + yields[:2] + yields[3:])))
        )
        passages = {
            "P1": rows[0].public(),
            "P2": rows[1].public(),
            "P3": {
                "text": "Net interest income was $12.7 billion, up year on year.",
                "edition": "https://example.com/news",
                "url": "https://example.com/news",
                "locator": "Paragraph",
                "available": DAY,
            },
        }

        def compile(text, code, quote, extra=()):
            claim = w.Claim(
                mode="fact",
                text=text,
                citations=[{"passage": code, "quote": x} for x in [quote, *extra]],
            )
            return w.compile_claim(claim, w.Task(q, DAY), passages, {})

        with self.assertRaisesRegex(ValueError, "reported net interest income"):
            compile(
                "Reported NII reached {{P3|$12.7 billion}}.",
                "P3",
                passages["P3"]["text"],
            )
        with self.assertRaisesRegex(ValueError, "reported net interest income"):
            compile(
                "Reported NII reached {{P3|$12.7}} billion.",
                "P3",
                passages["P3"]["text"],
            )
        with self.assertRaisesRegex(ValueError, "reported net interest income"):
            compile(
                "Reported NII was {{P1|$ 12,710}} million.", "P1", adjusted, [head[1]]
            )
        compile("Reported NII was {{P1|$ 12,580}} million.", "P1", report, [head[1]])
        compile("The interest-bearing deposit rate was {{P2|2.53}}%.", "P2", yields[-1])
        with self.assertRaises(ValueError):
            compile(
                "The interest-bearing deposit rate was {{P2|2.53}} billion.",
                "P2",
                yields[-1],
            )

    def test_only_dated_same_issuer_archive_can_lead_to_a_release(self):
        future = ROW.copy()
        future[3:5] = ["2023-05-11", "2023-05-11T12:00:00Z"]
        index = json.loads(registry(future))
        name = "CIK0000000701-submissions-023.json"
        shard = {"name": name, "filingFrom": "2023-05-01", "filingTo": "2023-05-11"}
        index["filings"]["files"] = [
            dict(shard, name="../" + name),
            dict(shard, name=name.replace("701", "702")),
            dict(shard, name=name.replace("023", "022"), filingFrom="2023-05-11"),
            dict(
                shard,
                name=name.replace("023", "025"),
                filingFrom="2023-03-01",
                filingTo="2023-04-30",
            ),
            shard,
            shard,
        ]
        records = json.loads(registry(ROW))["filings"]["recent"]
        for key, value in index["filings"]["recent"].items():
            records[key].extend(value)
        archive = json.dumps(records).encode()
        root = events.identity(ROW, DAY)[0]
        pages = {
            ownership.SUBMISSIONS + "CIK0000000701.json": json.dumps(index).encode(),
            ownership.SUBMISSIONS + name: archive,
            root + "q.htm": PARENT,
            root + "x.htm": EXHIBIT,
        }
        opened = []

        def get(url, *, max_bytes):
            opened.append(url)
            return pages[url]

        with TemporaryDirectory() as d:
            items, receipt = events.search("701", QUESTION, DAY, get, get, Path(d))
            self.assertTrue(items)
            self.assertEqual(opened, list(pages))
            self.assertEqual(receipt["archive_indices"], {name: events.digest(archive)})
            self.assertEqual(receipt["originals"][0][0], ROW)
            events.verify(items, [receipt], DAY, Path(d), QUESTION)
            with self.assertRaises(CaseError):
                events.verify(items, [receipt], "2023-05-08", Path(d), QUESTION)

    def test_preserve_group_operating_bridge_from_one_row_headline(self):
        question = (
            "How did Acorn's operating profit and net sales change in the quarter?"
        )
        headline = (
            "Operating profit of $410 million was down 3 percent. "
            "Adjusted operating profit of $455 million rose 2 percent in constant currency."
        )
        row = f"<table><tr><td>&bull;</td><td>{headline}</td></tr></table>"
        body = EXHIBIT.replace(b"</body>", row.encode() + b"</body>")
        items = events.excerpts(body, PARENT, ROW, DAY, "x.htm", question)
        self.assertTrue(any(headline in p.text for p in items))
        self.assertTrue(
            any(
                headline in p.text
                for p in find_primary({}, items, question, DAY).values()
            )
        )
        previous = events.excerpts(body, PARENT, ROW, DAY, "x.htm", question, version=2)
        self.assertFalse(any(headline in p.text for p in previous))
        with self.assertRaises(ValueError):
            events.excerpts(body, PARENT, ROW, "2023-05-08", "x.htm", question)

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

    def test_operations_exception_and_context(self):
        from evaluations.financegym_v2 import operand_units

        section = "Statements of income (In millions, except number of shares, which are reflected in thousands, and per-share amounts)"
        witness = "Widgets $ 1,400 1,300"
        table = (
            section
            + " | Quarter ended | March 2023 March 2022 | "
            + witness
            + " | Shares outstanding 120 115 | Earnings per share 1.12 1.05"
        )
        p = {
            "kind": events.KIND,
            "locator": "SEC statement A",
            "url": "https://example.org/statement",
            "text": table,
        }
        self.assertEqual(
            operand_units.input_unit("P1:1,400", {"P1": p}, {}),
            operand_units.unit("$ million"),
        )
        for bad in ["120", "115", "1.12", "1.05", "2023", "1,401"]:
            with self.assertRaises(ValueError):
                operand_units.input_unit("P1:" + bad, {"P1": p}, {})
        for wrong in [
            table.replace("1,300", "1,300 1,200"),
            table.replace("1.05", "1,400"),
            table.replace("millions", "units"),
        ]:
            self.assertIsNone(events.statement_basis({**p, "text": wrong}, "1,400"))
        claim = w.Claim(
            mode="fact",
            text="Widgets sold for ${{P1|1,400}} million.",
            citations=[{"passage": "P1", "quote": witness}],
        )
        task = w.Task(QUESTION, DAY)
        w.compile_claim(claim, task, {"P1": p}, {})
        for wrong in (
            "€{{P1|1,400}} million",
            "£{{P1|1,400}} million",
            "{{P1|1,400}} thousand",
            "{{P1|1,400}}%",
        ):
            claim.text = "Widgets sold for " + wrong + "."
            with self.assertRaises(ValueError):
                w.compile_claim(claim, task, {"P1": p}, {})

    def test_mpc_release_day_is_not_meeting_day(self):
        from evaluations.financegym_v2 import publisher_search as ps

        query = "Bank of England decision and wage growth"
        url = ps.calendar_urls(ps.BANK, query, date(2024, 6, 24))[0]
        hdr = "Monetary Policy Summary and minutes of the Monetary Policy Committee meeting ending on 19 June 2024 20 June 2024"
        lead = ps.macro_lead(url, "2024-06-20")
        self.assertIsNone(ps.macro_lead(url + "?edition=late", "2024-06-20"))
        self.assertIsNone(ps.macro_edition(url, "2024-06-19", lead, hdr))
        self.assertIsNone(
            ps.macro_edition(url, "2024-07-30", lead, hdr.replace("20 June", "20 July"))
        )
        self.assertEqual(
            ps.macro_edition(url, "2024-06-20", lead, hdr)["date"], "2024-06-20"
        )
        p = Passage(
            "Minutes",
            url + "#page=2",
            url,
            "Bank of England",
            "2024-06-20",
            "publisher_pdf",
            "p. 2",
            "Private sector regular pay growth eased slightly.",
        )
        self.assertEqual(list(ps.macro_context([p], query, "2024-06-20", {}, 100)), [p])
        self.assertFalse(list(ps.macro_context([p], query, "2024-06-19", {}, 100)))
        self.assertFalse(
            list(ps.macro_context([p], query, "2024-06-20", {"P1": p}, 100))
        )
        self.assertFalse(list(ps.macro_context([p], query, "2024-06-20", {}, 5)))

    def test_jobs_report_must_match_its_embargo(self):
        from evaluations.financegym_v2 import publisher_search as ps

        q = "US employment report and revisions"
        url = ps.calendar_urls(ps.LABOUR, q, date(2024, 7, 9))[0]
        lead = ps.macro_lead(url, "2024-07-09")
        self.assertIsNone(ps.macro_lead(url, "2024-07-04"))
        hdr = "Embargoed until 8:30 July 5, 2024 THE EMPLOYMENT SITUATION"
        self.assertEqual(
            ps.macro_edition(url, "2024-07-05", lead, hdr)["date"], "2024-07-05"
        )
        for wrong in [
            hdr.replace("July 5", "July 4"),
            hdr.replace("2024", "2025"),
            hdr.replace("EMPLOYMENT", "PRICE"),
        ]:
            self.assertIsNone(ps.macro_edition(url, "2024-07-05", lead, wrong))

    def test_separate_sections_of_one_archived_report(self):
        from evaluations.financegym_v2 import calculations
        from evaluations.financegym_v2 import operand_units as u
        from scripts.verified_arithmetic import Calculation

        header = "(dollars in millions): Three Months Ended March 31, 2024 March 31, 2023 Change Net sales by category: "
        row = "Equipment $ 7,402 $ 6,112 21 % Subscriptions 5,400 5,100 6 %"
        f = {
            "kind": "wayback",
            "edition": "https://example.org/archive",
            "locator": "document",
            "text": header + row,
        }
        another = {**f, "text": "Outstanding shares (in thousands) 9,000 10,000"}
        parts = {"P1": f, "P2": another}
        op = Calculation(
            metric="Service gain",
            unit="USD millions",
            left="P1:5,400",
            right="P1:5,100",
            operator="subtract",
        )
        values, errors = calculations.compile_plan(
            [op], parts, w.Task(QUESTION, DAY).rule
        )
        self.assertFalse(errors)
        self.assertEqual(values["C1"]["value"], "300")
        self.assertEqual(u.unit(values["C1"]["unit"]), u.Unit("$", 6))
        self.assertNotIn("USD", values["C1"]["unit"])
        for bad in ("Shares", "EPS", "Units", "Volumes", "CAD", "€", "AUD"):
            with self.assertRaises(ValueError):
                u.input_unit(
                    "P1:5,400",
                    {
                        **parts,
                        "P1": {**f, "text": f["text"].replace("Subscriptions", bad)},
                    },
                    {},
                )
        for bad in ("5,400 %", "5,400 shares", "5,400 1,000 5,400", "5,400 million"):
            self.assertIsNone(
                u.operating_amount(header + row.replace("5,400", bad), "5,400")
            )
        self.assertIsNone(u.operating_amount(header + row, "21"))

    def test_note_marker_needs_duplicate_total_in_identical_scope(self):
        header = "Statement of operations (In millions) | Three Months Ended | May 2023 May 2022 | "
        p = {
            "kind": events.KIND,
            "locator": "SEC statement demo",
            "edition": "https://example.org/statements",
            "text": header + "Services $ 2,312 1,480 | Total net sales (1) 5,420 4,900",
        }
        other = {
            **p,
            "text": header
            + "(1) Net sales by category: | Total net sales $ 5,420 $ 4,900",
        }
        self.assertEqual(events.statement_basis(p, "5,420", [other])[1], "millions")
        self.assertIsNone(events.statement_basis(p, "(1)", [other]))
        self.assertIsNone(events.statement_basis(p, "5,420", []))
        for key, value in [
            ("edition", "https://example.org/other"),
            ("text", other["text"].replace("May", "June")),
            ("text", other["text"].replace("(1)", "(2)")),
            ("text", other["text"].replace("4,900", "4,950")),
        ]:
            self.assertIsNone(
                events.statement_basis(p, "5,420", [{**other, key: value}])
            )


class AnnualGuidanceTests(unittest.TestCase):
    q = "At Acorn's first-quarter 2023 update, how many years of backlog does annual shipment guidance imply at the annual sales pace?"
    header = "Our 2023 guidance has been updated as follows:"
    sales = "Volume Sold (1) 10MW to 14MW Unchanged"
    table = f"<p>{header}</p><table><tr><td>Prior</td><td>Current</td></tr><tr><td>{sales}</td></tr></table>"

    def test_updated_table_needs_its_own_heading_and_current_column(self):
        def pick(html, version=17):
            doc = EXHIBIT.replace(b"</body>", html.encode() + b"</body>")
            return [
                p
                for p in events.excerpts(
                    doc, PARENT, ROW, DAY, "x.htm", self.q, version=version
                )
                if self.sales in p.text
            ]

        self.assertFalse(pick(self.table, 16))
        (table,) = pick(self.table)
        self.assertIn(table, find_primary({}, [table], self.q, DAY).values())
        self.assertEqual(table.text, self.header + " | Prior Current | " + self.sales)
        for bad in (
            self.table.replace("Our 2023", "Second quarter 2023"),
            self.table.replace("Current", "Forecast"),
            self.table.replace("2023", ""),
            self.table.replace("<table>", "<p>Unrelated figures</p><table>"),
            self.table + self.table.replace("10MW", "9MW"),
        ):
            self.assertFalse(pick(bad))

    def setUp(self):
        self.task = w.Task(self.q, DAY)
        self.ev = {}
        for i, text in enumerate(
            [
                "Acorn Corp Announces First Quarter 2023 Financial Results",
                "Expected sales backlog of 42 MW",
                self.header + " | Prior Current | " + self.sales,
            ],
            1,
        ):
            label = "release" if i != 3 else "guidance table"
            link = (
                "https://www.sec.gov/Archives/edgar/data/701/000000070123000123/x.htm"
            )
            self.ev[f"P{i}"] = Passage(
                "SEC 8-K",
                link,
                link,
                "SEC EDGAR",
                DAY,
                events.KIND,
                f"EX-99.1 {label} · {ROW[1]}",
                text,
            ).public()

    def compute(self):
        return w.reported_changes.derive(self.q, DAY, self.ev)

    def test_years_at_midpoint_bind_the_release_and_both_amounts(self):
        numbers = self.compute()
        self.assertEqual(numbers["C28"]["value"], "3.5")
        self.assertEqual(set(numbers["C28"]["evidence_ids"]), set(self.ev))
        text = "The backlog represents approximately {{C28}} years at the annual guidance midpoint."
        claim = w.Claim(
            mode="interpretation",
            text=text,
            citations=[w.core.Ref(passage="P2", quote=self.ev["P2"]["text"])],
        )
        with self.assertRaises(ValueError):
            w.compile_claim(claim, self.task, self.ev, numbers)
        claim = claim.model_copy(
            update={
                "citations": [
                    w.core.Ref(passage=k, quote=t)
                    for k, t in numbers["C28"]["signed_terms"]
                ]
            }
        )
        out = w.compile_claim(claim, self.task, self.ev, numbers)
        self.assertIn("3.5 years", out["text"])
        for word in ("approximately", "years", "midpoint"):
            with self.assertRaises(ValueError):
                w.compile_claim(
                    claim.model_copy(update={"text": text.replace(word, "")}),
                    self.task,
                    self.ev,
                    numbers,
                )
        self.ev["P3"]["text"] = self.ev["P3"]["text"].replace("14MW", "16MW")
        with self.assertRaises(ValueError):
            w.compile_claim(claim, self.task, self.ev, numbers)

    def test_incompatible_guidance_is_never_used(self):
        for key, prop, old, new in (
            ("P1", "available", DAY, "2023-05-11"),
            ("P1", "text", "First", "Second"),
            ("P1", "text", "Acorn", "Birch"),
            ("P2", "text", "42 MW", "42 GW"),
            ("P2", "edition", "x.htm", "other.htm"),
            ("P2", "locator", "EX-99.1", "EX-99.2"),
            ("P3", "text", "2023", "2024"),
            ("P3", "text", "Unchanged", "Withdrawn"),
            ("P3", "text", "14MW", "9MW"),
            ("P3", "text", "10MW", "0MW"),
            ("P3", "text", "Volume Sold", "Production Capacity"),
            ("P3", "text", "Prior Current", "Current Prior"),
            ("P3", "text", self.sales, self.sales + " | " + self.sales),
        ):
            with self.subTest(field=prop, value=new):
                before = self.ev[key][prop]
                self.assertIn(old, before)
                self.ev[key][prop] = before.replace(old, new)
                self.assertFalse(self.compute())
                self.ev[key][prop] = before
        self.ev["P4"] = {**self.ev["P2"], "text": "Expected sales backlog of 96 MW"}
        self.assertFalse(self.compute())
