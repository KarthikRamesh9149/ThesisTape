"""Offline SEP tests. All PDF fixtures here are generated, with artificial rates."""

from dataclasses import replace
from datetime import date
from io import BytesIO
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from evaluations.financegym_v2 import evidence, gateway, web_session
from evaluations.financegym_v2 import publisher_search as ps
from evaluations.financegym_v2.filing_context import expand_filing_context
from scripts.disney_hulu_case import CaseError

QUESTION = (
    "How did the September 2023 FOMC projections for the 2024 federal funds rate "
    "compare with June, and why was the target range unchanged?"
)
DAY = "2023-09-20"
DATE = date.fromisoformat(DAY)
ROOT = "https://www.federalreserve.gov/monetarypolicy/files/"
URL = ROOT + "fomcprojtabl20230920.pdf"
STATEMENT = ROOT + "monetary20230920a1.pdf"
DATELINE = "F or release at 2:00 p.m., EDT, September 20, 2023"
COVER = (
    f"{DATELINE} Summary of Economic Projections In conjunction with the Federal "
    "Open Market Committee (FOMC) meeting held on September 19-20, 2023, participants"
)
DECISION = "September 20, 2023 The Committee decided to maintain the target range."
COLUMNS = "2023 2024 2025 2026 Longer run"
HEADER = (
    f"{DATELINE} Table 1. Economic projections of Federal Reserve Board members and "
    "Federal Reserve Bank presidents, under their individual assumptions of "
    "projected appropriate monetary policy, September 2023 Median1 Cen tral Tendency2 "
    f"Range3 {COLUMNS} {COLUMNS} {COLUMNS}"
)
MEDIANS = "1.1 1.2 1.3 1.4 1.5"
PRIOR = "2.1 2.2 2.3 2.4"
ROWS = (
    "Memo: Projected appropriate policy path Federal funds rate "
    + MEDIANS
    + " 1.0-1.8" * 5
    + " 0.9-1.9" * 5
    + " June projection "
    + PRIOR
    + " 2.0-2.8" * 4
    + " 1.9-2.9" * 4
    + " V ariable P ercent"
)
BASIS = (
    "The projections for the federal funds rate are the value of the midpoint of "
    "the projected appropriate target range for the federal funds rate or the "
    "projected appropriate target level for the federal funds rate at the end of "
    "the specified calendar year or over the longer run. The June projections were "
    "made in conjunction with the meeting of the Federal Open Market Committee on "
    "June 13-14, 2023."
)
TABLE = f"{HEADER} Change in real GDP 2.9 2.8 June projection 2.0 {ROWS} Note: {BASIS}"


def pdf(*pages, mod="D:20230920111000-04'00'"):
    writer = PdfWriter()
    for text in pages:
        page = writer.add_blank_page(width=7800, height=210)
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
        content.set_data(f"BT /F1 5 Tf 5 190 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = content
    writer.add_metadata({"/ModDate": mod})
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def passages():
    raw = pdf(COVER, TABLE)
    row = gateway.direct_edition(URL, DAY, raw)
    return evidence.pdf_passages({**row, "sha256": evidence.digest(raw)}, raw)


class ProjectionArchive(TestCase):
    def test_named_vintage_and_request_bound(self):
        for q in (
            QUESTION,
            "Fed dot plot for September 2023",
            "FOMC SEP September 2023",
        ):
            self.assertIn((ps.FED, "/monetarypolicy/files/"), ps.routes(q))
            urls = ps.calendar_urls(ps.FED, q, DATE)
            self.assertEqual(urls[:2], [STATEMENT, URL])
            self.assertLessEqual(len(urls), 14)
            self.assertTrue(all("202309" in u for u in urls))
        self.assertFalse(ps.wants_projections("Fed rate decision on Sep 20"))
        self.assertFalse(ps.wants_projections("What is the ECB's projected rate?"))
        self.assertFalse(ps.calendar_urls(ps.FED, QUESTION, date(2023, 8, 30)))
        before = ps.calendar_urls(ps.FED, QUESTION, date(2023, 9, 19))
        self.assertNotIn(URL, before)
        self.assertNotIn(STATEMENT, before)
        self.assertTrue(
            all(
                "fomcproj" not in u
                for u in ps.calendar_urls(
                    ps.FED, "September 2023 FOMC target range decision", DATE
                )
            )
        )

    def test_authenticated_day_document_and_table(self):
        for bad in (
            URL.replace("https:", "http:"),
            URL.replace(".gov", ".gov.example"),
            URL.replace("20230920", "20230921"),
            URL.replace("20230920", "20230931"),
            URL.replace("20230920", "20230820"),
            URL + "#page=2",
            URL + "?edition=1",
        ):
            self.assertIsNone(ps.macro_lead(bad, DAY))
        self.assertIsNone(gateway.direct_edition(URL, DAY))
        self.assertIsNone(gateway.direct_edition(URL, "2023-09-19", pdf(COVER, TABLE)))
        for pages in (
            [COVER],
            [DECISION, TABLE],
            [COVER.replace("September 20", "September 19"), TABLE],
            [COVER.replace("19-20", "19-21"), TABLE],
            [COVER.replace("EDT", "EST"), TABLE],
            [COVER, TABLE.replace("September 20", "September 18")],
            [COVER, TABLE.replace("September 2023", "June 2023")],
        ):
            self.assertIsNone(gateway.direct_edition(URL, DAY, pdf(*pages)))
        late = pdf(COVER, TABLE, mod="D:20230921120000-04'00'")
        row = gateway.direct_edition(URL, DAY, late)
        with self.assertRaisesRegex(ValueError, "postdates availability"):
            evidence.pdf_passages({**row, "sha256": evidence.digest(late)}, late)

    def test_annual_medians_are_distinct_from_ranges_and_the_longer_run(self):
        parsed = ps.projection_table(DATE, TABLE)
        self.assertEqual(parsed.pair(2024), ("1.2", "2.2"))
        self.assertEqual(parsed.pair(2025), ("1.3", "2.3"))
        self.assertIsNone(parsed.pair(2026))
        self.assertIsNone(parsed.pair(2022))
        self.assertEqual(parsed.excerpts, (HEADER, ROWS, BASIS))
        for bad in (
            TABLE.replace("2024 2025", "2025 2024", 1),
            TABLE.replace("Median1", "Mean1"),
            TABLE.replace("Cen tral Tendency2 Range3", "Range3 Central Tendency2"),
            TABLE.replace("Federal funds rate", "Unemployment rate"),
            TABLE.replace("June projection", "March projection"),
            TABLE.replace("June 13-14, 2023", "June 13-14, 2022"),
            TABLE.replace("1.2", "1.1-1.3"),
            TABLE.replace("1.2", "9.2"),
            TABLE.replace(PRIOR, PRIOR + " 2.8"),
            TABLE.replace(MEDIANS, "1.1 1.2 1.3 1.4"),
            TABLE + " " + ROWS,
        ):
            self.assertIsNone(ps.projection_table(DATE, bad))

    def test_exact_witnesses_survive_packet_replay_and_context_expansion(self):
        source = passages()
        envelope = {
            "passages": [p.public() for p in source],
            "pdf_page_witnesses": web_session.page_witnesses(source),
        }
        replay = web_session.restore_passages(envelope, DAY)
        extra = evidence.find_primary({}, replay, QUESTION, DAY)
        final = expand_filing_context(extra, replay, QUESTION, DAY)
        self.assertEqual([p.text for p in final.values()], [HEADER, ROWS, BASIS])
        for p in final.values():
            self.assertIn(p.text, TABLE)
            self.assertIn(p.text, p.page_views[0])
            self.assertEqual(
                (p.url, p.locator, p.available), (URL + "#page=2", "p. 2", DAY)
            )
            self.assertNotIn("page_views", p.public())
        self.assertFalse(list(ps.macro_context(replay, QUESTION, DAY, final, 3600)))
        envelope["pdf_page_witnesses"][1]["views"] = ["Altered original page"]
        with self.assertRaises(CaseError):
            web_session.restore_passages(envelope, DAY)

    def test_claim_verifies_rate_meeting_column_and_edition(self):
        from evaluations.financegym_v2 import workflow as w

        source = passages()
        initial = evidence.select(source, [QUESTION], DAY)
        extra = evidence.find_primary(initial, source, QUESTION, DAY)
        for p in extra.values():
            if p not in initial.values():
                initial[f"P{len(initial) + 1}"] = p
        full = expand_filing_context(initial, source, QUESTION, DAY)
        self.assertTrue({HEADER, ROWS, BASIS} <= {p.text for p in full.values()})
        page = {
            f"P{i}": next(p for p in full.values() if p.text == excerpt)
            for i, excerpt in enumerate((HEADER, ROWS, BASIS), 1)
        }
        task = w.Task(QUESTION, DAY)
        self.assertIn(
            "projections table", w.first_request(task, "adaptive")["instructions"]
        )
        columns = w.comparison_context(task, page)["projection_columns"]["passages"]
        self.assertEqual(columns, {"years": "P1", "rates": "P2", "definition": "P3"})
        self.assertEqual(
            w.projection_ids(
                task, {k: evidence.Passage(**p.public()) for k, p in page.items()}
            ),
            columns,
        )
        self.assertFalse(w.projection_ids(task, {"P1": page["P1"]}))
        self.assertFalse(w.projection_ids(w.Task(QUESTION, "2023-09-19"), page))
        packet = {
            pid: {**p.public(), "proof": {"locator": p.locator}}
            for pid, p in page.items()
        }
        refs = [
            w.core.Ref(passage="P1", quote=HEADER[-148:]),
            w.core.Ref(passage="P2", quote=ROWS[:225]),
            w.core.Ref(passage="P3", quote=BASIS[108:300]),
        ]

        def compile_rate(
            meeting="September",
            year="2024",
            rate="1.2",
            unit="%",
            citations=refs,
            data=packet,
            when="year-end",
        ):
            text = (
                meeting + "’s median federal funds rate projection for " + when + " "
                "{{P1|" + year + "}} was {{P2|" + rate + "}}" + unit + "."
            )
            claim = w.Claim(mode="fact", text=text, citations=citations)
            return w.compile_claim(claim, w.Task(QUESTION, DAY), data, {})["text"]

        self.assertIn("1.2%", compile_rate())
        self.assertIn("2.2%", compile_rate("June", rate="2.2"))
        self.assertIn("1.4%", compile_rate(year="2026", rate="1.4"))
        for bad in [
            {"meeting": "June"},
            {"meeting": "March"},
            {"when": "mid-year"},
            {"when": "the first quarter of"},
            {"when": "the meeting in"},
            {"meeting": "June", "unit": " (percent)"},
            {"meeting": "June", "unit": ""},
            {"year": "2025"},
            {"year": "2026", "meeting": "June", "rate": "2.4"},
            {"rate": "1.8"},
            {"rate": "1.5"},
            {"unit": " basis points"},
            {"citations": refs[:2]},
            {"data": {**packet, "P3": {**packet["P3"], "edition": STATEMENT}}},
            {"data": {**packet, "P1": {**packet["P1"], "locator": "p. 3"}}},
            {"data": {**packet, "P2": {**packet["P2"], "available": "2023-09-21"}}},
        ]:
            with self.subTest(kind=list(bad)), self.assertRaises(ValueError):
                compile_rate(**bad)

    def test_targeted_selection_refuses_partial_or_mismatched_context(self):
        source = passages()
        for q in (
            QUESTION.replace("2024", "2026"),
            QUESTION.replace("September", "June"),
        ):
            self.assertFalse(list(ps.macro_context(source, q, DAY, {}, 3600)))
        self.assertFalse(list(ps.macro_context(source, QUESTION, DAY, {}, 400)))
        self.assertFalse(
            list(ps.macro_context(source, QUESTION, "2023-09-19", {}, 3600))
        )
        for edit in (
            {"locator": "p. 3"},
            {"url": URL + "#page=3"},
            {"publisher": "Other publisher"},
            {"available": "2023-09-18"},
            {"page_views": ()},
        ):
            rows = [replace(p, **edit) for p in source]
            self.assertFalse(list(ps.macro_context(rows, QUESTION, DAY, {}, 3600)))

    def test_gateway_keeps_decision_and_projections_together(self):
        for first in (URL, STATEMENT):
            calls = []

            def fetch(url, calls=calls, **limits):
                calls.append(url)
                return {URL: pdf(COVER, TABLE), STATEMENT: pdf(DECISION)}[url]

            with (
                TemporaryDirectory() as directory,
                patch.object(gateway, "candidates", return_value=[first]),
            ):
                task = SimpleNamespace(question=QUESTION, cutoff=DAY)
                reader = gateway.PublicGateway(task, directory, None, http=fetch)
                job = SimpleNamespace(query="Federal funds rate projections")
                for _ in range(2):
                    result = reader._publisher_record(job, {"sources": []}, DAY)
                    self.assertEqual(
                        {r["url"] for r in result["entries"]}, {URL, STATEMENT}
                    )
                    for row in result["entries"]:
                        self.assertTrue(reader._saved_pdf(row, DAY))
                self.assertEqual(len(calls), 2)
