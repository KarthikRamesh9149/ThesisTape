"""Synthetic contemporaneous report supplement with a three-measure comparison."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from evaluations.financegym_v2 import calculations as calc
from evaluations.financegym_v2 import evidence, ownership
from evaluations.financegym_v2 import issuer_events as events
from scripts.disney_hulu_case import CaseError
from tests.test_financegym_announcements import DAY, EXHIBIT, PARENT, ROW, registry

Q = "How much of Acorn's first-quarter 2023 benefit from higher express volume was lost to lower revenue per unit? Will second-quarter revenue rise?"
COVER = PARENT.replace(
    b"</body>", b'<a href="report.htm">99.3 Acorn Quarterly Financial Report</a></body>'
)
GROUP = "Express 710 650 9 497 520 (4) 700 800 (13)"
HEADERS = [
    "VOLUME AND REVENUE (Unaudited)",
    "Volume (Thousands of Units); Revenue (Dollars in Millions); Revenue Per Unit (Dollars)",
    "Quarters Ended March 31, 2023 and March 31, 2022",
    "Volume Revenue Revenue Per Unit",
    "2023 2022 % Change 2023 2022 % Change 2023 2022 % Change",
]


def exhibit(lines=None):
    lines = lines or [*HEADERS, GROUP, "Total 811 701 16 528 598 (12) 651 853 (24)"]
    body = "".join("<tr><td>" + s + "</td></tr>" for s in lines)
    return (
        "<DOCUMENT>\n<TYPE>EX-99.3\n<SEQUENCE>3\n<FILENAME>report.htm\n<TEXT><html><body>"
        "<p>Acorn Corp Announces First Quarter 2023 Results</p><table>"
        + body
        + "</table>"
        "<p>Express volume increased as customers replenished inventories.</p></body></html></TEXT></DOCUMENT>"
    ).encode()


def parse(raw=None, q=Q, day=DAY):
    return events.excerpts(raw or exhibit(), COVER, ROW, day, "report.htm", q)


class VolumeReport(TestCase):
    def test_linked_supplement_and_receipt_replay(self):
        root = events.identity(ROW, DAY)[0]
        pages = {
            ownership.SUBMISSIONS + "CIK0000000701.json": registry(ROW),
            root + "q.htm": COVER,
            root + "x.htm": EXHIBIT,
            root + "report.htm": exhibit(),
        }
        calls = []

        def get(url, **kw):
            calls.append(url)
            return pages[url]

        with TemporaryDirectory() as directory:
            folder = Path(directory)
            rows, status = events.search("701", Q, DAY, get, get, folder)
            self.assertEqual(len(calls), 4)
            self.assertEqual(status["statement_version"], 16)
            self.assertEqual(len(status["originals"]), 2)
            events.verify(rows, [status], DAY, folder, Q)
            prior = {
                **status,
                "statement_version": 15,
                "originals": status["originals"][:1],
            }
            events.verify(
                [p for p in rows if p.edition.endswith("/x.htm")],
                [prior],
                DAY,
                folder,
                Q,
            )
            table, discussion = parse()
            primary = evidence.find_primary({}, rows, Q, DAY)
            self.assertIn(table, primary.values())
            self.assertIn(discussion, primary.values())
            with self.assertRaises(CaseError):
                events.verify(
                    [replace(p, text=p.text + " altered") for p in rows],
                    [status],
                    DAY,
                    folder,
                    Q,
                )
        self.assertNotIn("report.htm", events.announcements(COVER, ROW, Q, version=15))
        self.assertNotIn(
            "report.htm",
            events.announcements(COVER, ROW, "What was first quarter 2023 volume?"),
        )
        self.assertNotIn(
            "report.htm",
            events.announcements(
                COVER.replace(b"report.htm", b"../report.htm"), ROW, Q
            ),
        )
        self.assertFalse(parse(exhibit().replace(b"EX-99.3", b"EX-99.4")))
        with self.assertRaises(ValueError):
            parse(day="2023-05-08")

    def test_no_wrong_period_issuer_direction_or_ambiguous_row(self):
        for change in (
            ("First Quarter 2023 Results", "Second Quarter 2023 Results"),
            ("Acorn Corp", "Other Corp"),
            ("March 31, 2022", "March 30, 2022"),
            ("March 31, 2023", "June 30, 2023"),
            ("Thousands of Units", "Millions of Units"),
            ("2023 2022 % Change", "2022 2023 % Change"),
            ("710 650", "710"),
            ("Quarters Ended", "Years Ended"),
        ):
            with self.subTest(change=change):
                self.assertFalse(
                    parse(exhibit().replace(change[0].encode(), change[1].encode(), 1))
                )
        self.assertFalse(parse(exhibit([*HEADERS, GROUP, GROUP])))
        self.assertFalse(parse(q=Q.replace("2023", "2022")))
        self.assertFalse(parse(q=Q.replace("first-quarter", "Q2")))
        with self.assertRaises(ValueError):
            parse(q=Q.replace("first-quarter", "Q2 compared with first-quarter"))
        self.assertFalse(parse(q=Q.replace("express", "freight")))
        with self.assertRaises(ValueError):
            parse(q=Q.replace("2023", "2023 and Q2 2023"))
        self.assertFalse(parse(exhibit([*HEADERS, "Years Ended December 31", GROUP])))

    def test_rounding_reconciliation_and_directional_products(self):
        source = parse()[0].public()
        passages = {"P1": source}
        plan = calc.volume_plan(Q, passages, DAY)
        vals, err = calc.compile_plan(plan.operations, passages, None)
        self.assertFalse(err)
        self.assertEqual(
            [Decimal(vals[k]["value"]) for k in ("C2", "C4", "C6", "C7")],
            [48, 71, -23, -23],
        )
        self.assertEqual(
            Decimal(vals["C5"]["value"]).quantize(Decimal("0.1")), Decimal("147.9")
        )
        self.assertTrue(all(c["evidence_ids"] == ["P1"] for c in vals.values()))
        self.assertIsNone(calc.volume_plan(Q, passages, "2023-05-08"))
        self.assertIsNone(calc.volume_plan(Q, {**passages, "P2": source}, DAY))
        for old, new in (
            ("497", "110"),
            ("710", "650"),
            ("700", "810"),
            ("2023 2022", "2022 2023"),
        ):
            p = {**source, "text": source["text"].replace(old, new)}
            self.assertIsNone(calc.volume_plan(Q, {"P1": p}, DAY))
        for right in ("P1:700", "P2:800", "P1:497", "P1:9"):
            ops = plan.operations[:1] + [
                plan.operations[1].model_copy(update={"right": right})
            ]
            vals, err = calc.compile_plan(ops, {**passages, "P2": source}, None)
            self.assertIn("C2", err)
            self.assertNotIn("C2", vals)
