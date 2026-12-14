"""Dated British retail tables, extracted from synthetic PDF text layers."""

import unittest
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import patch

from evaluations.financegym_v2 import evidence, web_session
from evaluations.financegym_v2 import publisher_search as ps
from scripts.disney_hulu_case import CaseError

Q = "How did Great Britain's retail sales in February 2021 compare with the three-month trend?"
DAY = "2021-03-26"
STAMP = "20210326081305"
ORIGINAL = "https://www.ons.gov.uk/businessindustryandtrade/retailindustry/bulletins/retailsales/february2021/pdf"
URL = f"https://web.archive.org/web/{STAMP}/{ORIGINAL}"
COVER = "Retail sales, Great Britain: February 2021 Release date: 26 March 2021"
TEXT = "Page 2 of 4 Sales volumes rose by 1.0% in the three months to February 2021 compared with the previous three months."
ROW = "Feb −1.1 −2.2 3.3 −4.4 5.5 6.6 7.7 8.8 9.9 10.0"
RAW = b"%PDF-test"
DOC = {
    "kind": "wayback",
    "available": DAY,
    "url": URL,
    "title": "Archived PDF",
    "blocks": [COVER],
    "proof": {
        "capture": STAMP,
        "original_url": ORIGINAL,
        "original_sha256": sha256(RAW).hexdigest(),
    },
}


def panel(key="KPSA3"):
    basis, codes = ps._ONS_TABLES[key]
    return "\n".join(
        [
            key,
            "RETAIL SALES INDEX: VOLUME SEASONALLY ADJUSTED",
            "PERCENTAGE CHANGE " + basis,
            "Predominantly non-food stores",
            "All All",
            "including excluding",
            "Non-store automotive",
            "fuel1 fuel1 food stores",
            "retailing fuel1",
            "AGG 21 AGG 21X AGG 1 AGG 12 47.19 AGG 5 AGG 7 AGG 13 AGG 14 47.30",
            "Percentage change",
            codes,
            "2021 Jan 0.0 0.0 0.0 0.0 0.0 0.0 0.0 0.0 0.0 0.0",
            ROW,
            "Revision to percentage change",
            "2021 Jan 0.0",
            ROW.replace("9.9", "13.3"),
        ]
    )


def extract(*pages, day=DAY, q=Q, raw=RAW):
    ps._ons_pages.cache_clear()
    pdf = SimpleNamespace(
        pages=[SimpleNamespace(extract_text=lambda t=t: t) for t in pages]
    )
    with patch("pypdf.PdfReader", return_value=pdf):
        return ps.ons_retail_context(
            {URL: raw}, {"request": {"max_date": day}, "sources": [DOC, DOC]}, q, day
        )


class ONSRetail(unittest.TestCase):
    def test_table_basis_separate_and_replay_bound_to_each_page(self):
        rows = extract(COVER, TEXT, panel(), panel("KPSA4"))
        self.assertEqual(len(rows), 5)
        self.assertEqual(
            [p.text for p in rows if p.text.startswith("Feb ")], [ROW, ROW]
        )
        self.assertNotIn("13.3", " ".join(p.text for p in rows))
        env = {
            "passages": [p.public() for p in rows],
            "pdf_page_witnesses": web_session.page_witnesses(rows),
        }
        self.assertEqual(len(env["pdf_page_witnesses"]), 3)
        restored = web_session.restore_passages(env, DAY)
        chosen = evidence.find_primary({}, restored, Q, DAY)
        self.assertEqual(set(chosen.values()), set(rows))
        self.assertFalse(list(ps.macro_context(rows, Q, DAY, chosen, 3600)))
        self.assertFalse(list(ps.macro_context(rows, Q, DAY, {}, 10)))
        env["passages"][2]["text"] = "Feb 999.0 altered amounts"
        with self.assertRaises(CaseError):
            web_session.restore_passages(env, DAY)

    def test_period_specific_units_must_be_from_the_same_published_page(self):
        from evaluations.financegym_v2 import workflow as w

        def sample(text):
            return {
                "edition": URL,
                "available": DAY,
                "kind": "publisher_pdf",
                "url": URL + "#page=8",
                "locator": "p. 8",
                "publisher": "www.ons.gov.uk",
                "title": "Consumer bulletin | KPSA3 | volume",
                "text": text,
            }

        head, _ = ps._ons_row(panel().splitlines(), ps._ons_period(Q, URL, DAY))
        sources = {"P1": sample(head), "P2": sample(ROW)}
        claim = w.Claim(
            mode="fact",
            text="Monthly retail sales volumes decreased by {{P2|−1.1}}%.",
            citations=[w.core.Ref(passage="P2", quote=ROW)],
        )
        self.assertEqual(
            set(w.compile_claim(claim, w.Task(Q, DAY), sources, {})["pids"]),
            {"P1", "P2"},
        )
        for change in (
            {"locator": "p. 9"},
            {"text": head.replace("KPSA3", "KPSA4")},
            {"text": head[:-2]},
            {"edition": URL + "other"},
            {"available": "2021-03-27"},
        ):
            pages = {**sources, "P1": {**sources["P1"], **change}}
            with (
                self.subTest(change=change),
                self.assertRaises((CaseError, ValueError)),
            ):
                w.compile_claim(claim, w.Task(Q, DAY), pages, {})
        for literal in ("1.1", "−1", "10.00", "2.2"):
            self.assertIsNone(ps.ons_percentage(sources, "P2", literal, Q, DAY))
        self.assertIsNone(ps.ons_percentage(sources, "P2", "−1.1", Q, "2021-03-25"))

    def test_wrong_date_source_or_digest(self):
        self.assertFalse(extract(COVER, TEXT, q=Q.replace("February", "January")))
        self.assertFalse(extract(COVER, TEXT, day="2021-03-25"))
        self.assertFalse(extract(COVER, TEXT, raw=RAW + b"x"))
        self.assertFalse(extract(COVER.replace("26 March", "27 March"), TEXT))
        self.assertFalse(extract(COVER.replace("February", "January"), TEXT))
        self.assertFalse(
            ps._ons_period(Q, URL.replace(".gov.uk/", ".gov.uk.other/"), DAY)
        )
        self.assertFalse(
            ps._ons_period(Q, URL.replace(STAMP, "20210415000000"), "2021-04-16")
        )

    def test_reject_revision_only_ragged_swapped_or_ambiguous(self):
        self.assertFalse(extract(COVER, panel(), panel()))
        for old, new in [
            ("VOLUME", "VALUE"),
            ("ON PREVIOUS MONTH", "ON PREVIOUS YEAR"),
            ("J5DL JO6C", "JO6C J5DL"),
            ("2021 Jan", "2020 Jan"),
            ("Feb ", "Mar "),
            ("9.9 ", ""),
            ("9.9 ", "− "),
            ("Revision to", "Estimate of"),
            ("AGG 14 47.30", "47.30 AGG 14"),
        ]:
            self.assertFalse(extract(COVER, panel().replace(old, new)))

    def test_legacy_archived_text_stays_eligible_as_prose_only(self):
        passages = evidence.archived_passages(
            {"request": {"max_date": DAY}, "sources": [{**DOC, "blocks": [TEXT]}]}, DAY
        )
        self.assertEqual(list(ps.macro_context(passages, Q, DAY, {}, 3600)), passages)
        self.assertFalse(list(ps.macro_context(passages, Q, "2021-03-24", {}, 3600)))
