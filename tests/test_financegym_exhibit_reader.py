"""An explicit source identity, a same-folder link and intact evidence are all required."""

import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from evaluations.financegym_v2 import issuer_events as events
from evaluations.financegym_v2 import ownership
from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evidence import find_primary
from scripts.disney_hulu_case import CaseError
from tests.test_financegym_announcements import DAY, EXHIBIT, PARENT, ROW, registry

QUESTION = "What explains Acorn's third quarter sales and profit? Trace the dealer inventory risk."
FORM = b'<ix:nonnumeric name="dei:DocumentType">8-K</ix:nonnumeric>'
COVER = PARENT.replace(b">8-K<", b'><b style="font-weight:bold;">8-K</b><').replace(
    b"</body>",
    b'<a href="slides.htm">Quarterly earnings conference call information</a></body>',
)
SLIDE = b"""<DOCUMENT>
<TYPE>EX-99.3
<SEQUENCE>3
<FILENAME>slides.htm
<TEXT><html><body>
<table><tr><td>6 Acorn Holdings | Third Quarter Earnings Call
Retail Sales and Dealer Inventories
Acorn Dealer Inventories
North America 2023 2022
Widgets 12% 21%
Other products 9% 7%
In units as a % of trailing 12 months retail sales
</td></tr></table>
<table><tr><td>Acorn margin slide 2023 2022 4% 8% mix currency price growth</td></tr></table>
</body></html></TEXT></DOCUMENT>"""


class ForecastScope(unittest.TestCase):
    anchor = "Will the segment margin improve year over year in the next quarter?"
    extra = "Did the annual segment outlook and year-to-date results imply a higher quarterly operating margin?"

    def make_need(self, anchor=None):
        return w.Need(
            anchor=anchor or self.anchor,
            question=self.extra,
            search=w.core.Search(
                query="Third quarter segment operating margin and outlook",
                titles=["Acorn"],
                filing_terms="segment outlook",
            ),
        )

    def resolve(self, question, need):
        task = w.Task(question, "2023-05-10")
        return w.needs_for(task, w.Plan(needs=[need], requires_calculation=True))["R1"]

    def test_forecast_cannot_be_replaced_with_a_guidance_calculation(self):
        need = self.make_need()
        chosen = self.resolve("Explain Acorn's sales. " + self.anchor, need)
        self.assertEqual(chosen.question, self.anchor)
        self.assertEqual(chosen.search, need.search)
        self.assertEqual(need.question, self.extra)

    def test_explicit_method_and_historical_bridge_stay_required(self):
        for question, anchor in [
            ("Based on guidance, " + self.anchor, self.anchor),
            (
                "Use the full-year outlook to calculate the implied margin. "
                + self.anchor,
                self.anchor,
            ),
            (self.extra, self.extra),
            (
                "Calculate the quarterly margin from the annual estimate.",
                "Calculate the quarterly margin from the annual estimate.",
            ),
        ]:
            need = self.make_need(anchor)
            self.assertEqual(self.resolve(question, need), need)


class FilingFormat(unittest.TestCase):
    def test_wrapped_inline_form_only(self):
        for markup in (
            b"<b>8-K</b>",
            b'<span class="x"><strong>8-K</strong></span>',
            b"8-K",
        ):
            parent = PARENT.replace(b">8-K<", b">" + markup + b"<")
            self.assertEqual(events.announcements(parent, ROW), ["x.htm"])
        for replacement in (
            b"<!--" + FORM + b"-->",
            b'<meta name="dei:DocumentType">8-K</meta>',
            b"<script>" + FORM + b"</script>",
            FORM.replace(b"8-K", b"<b>8-K</b>/A"),
            FORM.replace(b"8-K", b"<span>8-K/A</span>"),
            FORM + FORM.replace(b"8-K", b"10-K"),
            FORM.replace(b"8-K", b"<b>8-K</i>"),
            FORM.replace(b"8-K", b"<script>8-K</script>"),
            FORM.replace(b"</ix:nonnumeric>", b""),
        ):
            with self.subTest(m=replacement), self.assertRaises(ValueError):
                events.announcements(PARENT.replace(FORM, replacement), ROW)

    def test_dated_main_and_supplement_keep_comparator_and_denominator(self):
        root = events.identity(ROW, DAY)[0]
        pages = {
            ownership.SUBMISSIONS + "CIK0000000701.json": registry(ROW),
            root + "q.htm": COVER,
            root + "x.htm": EXHIBIT,
            root + "slides.htm": SLIDE,
        }

        def transport(url, *, max_bytes):
            self.assertLess(len(pages[url]), max_bytes)
            return pages[url]

        with TemporaryDirectory() as d:
            folder = Path(d)
            rows, status = events.search(
                "701", QUESTION, DAY, transport, transport, folder
            )
            self.assertFalse(status["failures"])
            self.assertEqual(len(status["originals"]), 2)
            self.assertEqual(status["statement_version"], 15)
            for version in (6, 7, 8, 9, 10, 11, 12, 13, 14):
                legacy = dict(status, statement_version=version)
                events.verify(rows, [legacy], DAY, folder, QUESTION)
            (inventory,) = [r for r in rows if r.edition.endswith("slides.htm")]
            for phrase in (
                "2023 2022",
                "Widgets 12% 21%",
                "Other products 9% 7%",
                "trailing 12 months retail sales",
            ):
                self.assertIn(phrase, inventory.text)
            self.assertNotIn("margin slide", inventory.text)
            self.assertIn(inventory, find_primary({}, rows, QUESTION, DAY).values())
            events.verify(rows, [status], DAY, folder, QUESTION)
            with self.assertRaises(CaseError):
                events.verify(rows, [status], "2023-05-08", folder, QUESTION)
            with self.assertRaises(CaseError):
                events.verify(
                    [replace(r, text=r.text.replace("12%", "72%")) for r in rows],
                    [status],
                    DAY,
                    folder,
                    QUESTION,
                )
            with self.assertRaises(CaseError):
                events.verify(
                    rows, [{**status, "statement_version": 3}], DAY, folder, QUESTION
                )

    def test_wrong_or_irrelevant_supplements_do_not_supply_numbers(self):
        question = "What was Acorn's third quarter comparable sales growth?"
        for raw in (
            SLIDE.replace(b"Acorn", b"Example"),
            SLIDE.replace(b"trailing 12 months retail sales", b"unknown basis"),
            SLIDE.replace(b"12% 21%", b"unknown").replace(b"9% 7%", b"n/a"),
        ):
            self.assertEqual(
                events.excerpts(raw, COVER, ROW, DAY, "slides.htm", QUESTION), []
            )
        for parent, raw, ask in (
            (COVER.replace(b"slides.htm", b"../slides.htm"), SLIDE, QUESTION),
            (COVER, SLIDE.replace(b"EX-99.3", b"EX-10.3"), QUESTION),
            (COVER, SLIDE, question),
            (COVER, SLIDE.replace(b"slides.htm", b"other.htm"), QUESTION),
            (COVER.replace(b"0701", b"0702"), SLIDE, QUESTION),
        ):
            with self.assertRaises(ValueError):
                events.excerpts(raw, parent, ROW, DAY, "slides.htm", ask)

    def test_prior_version_preserves_prior_table_text(self):
        exhibit = EXHIBIT.replace(
            b"Comparable sales</td>", "Comparable sales\u200b</td>".encode()
        )

        def table(version):
            rows = events.excerpts(
                exhibit,
                PARENT,
                ROW,
                DAY,
                "x.htm",
                "What happened to Acorn's comparable sales and transactions?",
                version=version,
            )
            return next(r.text for r in rows if " table " in r.locator)

        self.assertIn("\u200b", table(3))
        self.assertNotIn("\u200b", table(4))
