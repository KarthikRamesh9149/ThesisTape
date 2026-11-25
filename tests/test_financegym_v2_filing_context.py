"""Long-filing context must preserve source locations, captured evidence and prompt limits."""

import unittest
from dataclasses import replace

from evaluations.financegym_v2 import evidence
from evaluations.financegym_v2.filing_context import (
    expand_filing_context,
    has_statement,
    pack_page,
    wire_chars,
)


class Page:
    def __init__(self, text):
        self.text = text

    def extract_text(self, extraction_mode="plain"):
        return self.text


class FilingContextTest(unittest.TestCase):
    def setUp(self):
        self.url = "https://issuer.example/report.pdf"
        opening = "Consolidated Statement of Earnings. Revenue and cost of sales. "
        phrase = "Net revenues increased during the year driven by higher volume. "
        self.rows = [
            p
            for n in range(1, 20)
            for p in evidence.pdf_page_passages(
                "Annual report",
                self.url,
                "Issuer",
                "2022-11-01",
                n,
                Page(
                    opening
                    + (phrase + f"Segment {n} reported 135 115 95. ")
                    * (12 if n == 1 else 3)
                ),
            )
        ]

    def test_private_source_page_is_omitted_from_every_prompt(self):
        for p in self.rows:
            self.assertTrue(p.page_views)
            self.assertNotIn("page_views", p.public())
            self.assertEqual(p, replace(p, page_views=()))

    def test_joined_and_additional_excerpts_are_literal_and_budgeted(self):
        first = [p for p in self.rows if p.locator == "p. 1"]
        self.assertGreater(len(first), 1)
        pool = [
            *self.rows,
            replace(first[0], text="separate XBRL item", kind="sec_xbrl"),
        ]
        orig = {f"P{i}": p for i, p in enumerate([*first, pool[-1]], 1)}
        new = expand_filing_context(
            orig, pool, "What drove the changes in net revenues?", "2022-11-02"
        )
        self.assertNotEqual(orig, new)
        self.assertIn(pool[-1], new.values())
        self.assertLessEqual(wire_chars(new.values()), wire_chars(orig.values()))
        self.assertLessEqual(
            sum(len(p.text) for p in new.values()),
            sum(len(p.text) for p in orig.values()),
        )
        for p in new.values():
            if p.kind == "publisher_pdf":
                self.assertTrue(any(p.text in view for view in p.page_views))
        self.assertEqual(
            new,
            expand_filing_context(
                orig,
                list(reversed(pool)),
                "What drove the changes in net revenues?",
                "2022-11-02",
            ),
        )

    def test_page_merges_require_a_contiguous_source_span(self):
        p = self.rows[0]
        blocks = [
            replace(p, text=t)
            for t in ("Annual sales rose", "sales rose 8%", "8% growth")
        ]
        self.assertEqual(
            [a.text for a in pack_page(blocks, ["Annual sales rose 8% growth"])],
            ["Annual sales rose 8% growth"],
        )
        joined = pack_page(blocks, ["Annual sales rose", "sales rose 8%", "8% growth"])
        self.assertCountEqual([a.text for a in joined], [a.text for a in blocks])

    def test_cutoff_and_edition_collisions_cannot_supply_original_page_text(self):
        p = self.rows[0]
        future = replace(
            p,
            text="Future revenue information",
            available="2023-04-02",
            page_views=("Future revenue information",),
        )
        wrong = replace(
            p,
            url="https://other.example/page#page=1",
            text="Other issuer revenue",
            page_views=("Other issuer revenue",),
        )
        conflict = replace(p, page_views=(p.text + " conflict canary",))
        query = "What revenue changes were reported?"
        visible = {f"P{i}": row for i, row in enumerate(self.rows[:3], 1)}
        for injected in (future, wrong, conflict):
            got = expand_filing_context(
                visible, [*self.rows, injected], query, "2022-11-02"
            )
            self.assertFalse(
                any(
                    "Future revenue" in r.text
                    or "Other issuer" in r.text
                    or "conflict canary" in r.text
                    for r in got.values()
                )
            )
        self.assertIs(
            visible, expand_filing_context(visible, self.rows[:3], query, "2022-11-02")
        )

    def test_split_heading_still_identifies_a_full_statement(self):
        text = (
            "Consolidated balance shee t. Current assets. Current liabilities. "
            "Cash and cash equivalents. Inventories. Total assets. Total liabilities. "
            "Retained earnings. Long-term debt."
        )
        self.assertTrue(has_statement(text, ["balance"]))
        self.assertFalse(
            has_statement(
                "Table of contents. Consolidated balance sheets.", ["balance"]
            )
        )
