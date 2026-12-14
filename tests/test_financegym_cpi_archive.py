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

from evaluations.financegym_v2 import evidence, gateway, web_session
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


def sample_pdf(modified, header=HEADER, trailing=None):
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    texts = [header]
    if trailing:
        texts.extend(["Second page", "Third page", trailing])
    for text in texts:
        page = writer.add_blank_page(width=1800, height=400)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        content = DecodedStreamObject()
        content.set_data(f"BT /F1 5 Tf 5 300 Td ({text}) Tj ET".encode())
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


class CPIRollover(TestCase):
    question = (
        "What did the March 2024 US CPI report show? Will the annual rise in "
        "unadjusted all-items CPI-U be higher in April than in March?"
    )
    end = "2024-04-15"
    latest = URL.replace("10122023", "04122024")
    older = URL.replace("10122023", "05122023")
    text = (
        "Not seasonally adjusted CPI measures The Consumer Price Index for All Urban "
        "Consumers (CPI-U) increased 1.1 percent over the last 12 months to an index "
        "level of 123.456 (1982-84=100). For the month, the index increased 0.1 percent "
        "prior to seasonal adjustment."
    )

    def setUp(self):
        self.periods = ps.cpi_rollover(self.question, self.end)
        self.cover = (
            HEADER.replace("Thursday, October 12, 2023", "Friday, April 12, 2024")
            .replace("SEPTEMBER 2023", "MARCH 2024")
            .replace("in September", "in March")
        )
        self.adjacent = " The Consumer Price Index for Urban Wage Earners (CPI-W) rose."
        self.prior = (
            HEADER.replace("Thursday, October", "Friday, May")
            .replace("SEPTEMBER", "APRIL")
            .replace("in September", "in April")
        )
        self.pdfs = {
            self.latest: sample_pdf(
                "D:20240411100000-04'00'", self.cover, self.text + self.adjacent
            ),
            self.older: sample_pdf(
                "D:20230511100000-04'00'",
                self.prior,
                (self.text + self.adjacent).replace("123.456", "121.234"),
            ),
        }

    def test_repeated_change_recomputes_the_annual_rate_at_both_rounding_edges(self):
        from evaluations.financegym_v2 import calculations

        def run(level, current="101.000", move="increased 0.1", before="increased 1.1"):
            packet = {}
            for key, url, value in (
                ("P1", self.latest, current),
                ("P2", self.older, level),
            ):
                row = gateway.direct_edition(url, self.end, self.pdfs[url])
                packet[key] = {
                    **row,
                    "edition": url,
                    "url": url + "#page=4",
                    "locator": "p. 4",
                    "kind": "publisher_pdf",
                    "text": self.text.replace("123.456", value)
                    .replace("increased 0.1", move)
                    .replace("increased 1.1", before),
                }
            return calculations.cpi_repeat_scenario(self.question, self.end, packet)

        verdict = "versus_previous_annual_over_whole_interval"
        self.assertEqual(run("100.000")["illustrative_annual_pct"], "1.1")
        self.assertEqual(run("100.000")[verdict], "rounding-sensitive")
        self.assertEqual(run("100.000", current="102.000")[verdict], "higher")
        self.assertEqual(run("100.000", move="decreased 0.2")[verdict], "lower")
        # Exactly touching the half-tick boundary must not exclude a possible tie.
        self.assertEqual(
            run("100.000", current="100.000", before="increased 0.0")[verdict],
            "rounding-sensitive",
        )
        self.assertFalse(run("000.000"))
        self.assertFalse(run("100.000", move="increased 0.01"))

    def test_initial_article_in_bls_pdf_restores_exact_original_quote_only(self):
        from evaluations.financegym_v2 import workflow as w

        quote = "The index for food increased by 0.2 percent."
        row = {
            "publisher": "Bureau of Labor Statistics",
            "kind": "publisher_pdf",
            "locator": "p. 3",
            "edition": self.latest,
            "text": quote.replace("The ", "T he "),
        }
        ref = w.core.Ref(passage="P1", quote=quote)
        self.assertEqual(w.printed_leader(ref, {"P1": row}).quote, row["text"])
        for changes in (
            {"text": row["text"] * 2},
            {"publisher": "Other"},
            {"text": row["text"].replace("0.2", "0.3")},
            {"kind": "wayback"},
        ):
            self.assertEqual(w.printed_leader(ref, {"P1": {**row, **changes}}), ref)

    def test_requires_identified_annual_unadjusted_next_month_comparison(self):
        self.assertEqual(
            self.periods,
            {
                "current_month": "March 2024",
                "forecast_month": "April 2024",
                "comparison_month": "April 2023",
            },
        )
        for old, new in (
            ("US CPI", "Canadian CPI"),
            ("US CPI", "Canadian CPI-U"),
            ("unadjusted", "seasonally adjusted"),
            ("annual", "monthly"),
            ("all-items", "core"),
            ("CPI-U", "CPI-W"),
            ("CPI-U", "C-CPI-U"),
            ("in April", "in May"),
            ("in April", "in April 2025"),
            ("than in March", "than in February"),
        ):
            self.assertIsNone(
                ps.cpi_rollover(self.question.replace(old, new), self.end)
            )
        self.assertIsNone(ps.cpi_rollover(self.question, "2024-03-31"))
        leads = ps.calendar_urls(ps.LABOUR, self.question, date.fromisoformat(self.end))
        self.assertLessEqual(len(leads), 6)
        self.assertEqual(leads[:2], [self.latest, self.older])
        self.assertTrue(all(ps.macro_lead(url, self.end) for url in leads))
        rollover = (
            self.question.replace("March 2024", "December 2023")
            .replace("in April", "in January")
            .replace("in March", "in December")
        )
        self.assertEqual(
            ps.cpi_rollover(rollover, "2024-01-15")["comparison_month"], "January 2023"
        )

    def test_replay_select_and_primary_keep_exact_pair_and_current_headline(self):
        calls = []

        def fetch(url, **limits):
            calls.append(url)
            return self.pdfs[url]

        task = SimpleNamespace(question=self.question, cutoff=self.end)
        job = SimpleNamespace(query="US CPI March 2024", titles=[], filing_terms="")
        with (
            TemporaryDirectory() as directory,
            patch.object(gateway, "candidates", return_value=[URL, self.latest]),
            patch.object(
                gateway.PublicGateway,
                "_archive_search",
                return_value={
                    "sources": [],
                    "request": {"max_date": self.end},
                    "service_failures": {},
                },
            ),
        ):
            reader = gateway.PublicGateway(task, directory, None, http=fetch)
            reader.library = []
            rows = reader([job], self.end)
            self.assertEqual(calls, [self.latest, self.older])
            record = reader._publisher_record(job, {"sources": []}, self.end)
            self.assertEqual(len(record["entries"]), 2)
            self.assertEqual(calls, [self.latest, self.older])
            old = next(r for r in record["entries"] if r["url"] == self.older)
            (reader.directory / (old["sha256"] + ".pdf")).write_bytes(
                self.pdfs[self.older] + b"x"
            )
            with self.assertRaisesRegex(ValueError, "bytes have changed"):
                reader._saved_pdf(old, self.end)
        packet = web_session.restore_passages(
            {
                "passages": [p.public() for p in rows],
                "pdf_page_witnesses": web_session.page_witnesses(rows),
            },
            self.end,
        )
        selected = evidence.select(packet, [job.query], self.end, limit=1)
        for p in evidence.find_primary(
            selected, packet, self.question, self.end
        ).values():
            if p not in selected.values():
                selected[f"P{len(selected) + 1}"] = p
        self.assertTrue(any(self.cover in p.text for p in selected.values()))
        self.assertFalse(any("CPI-W" in p.text for p in selected.values()))
        ids = ps.cpi_rollover_evidence(self.question, self.end, selected)
        self.assertEqual(set(ids), {"current", "comparison"})
        for role, pid in ids.items():
            p = selected[pid]
            self.assertIn(p.text, p.page_views[0])
            self.assertEqual(p.locator, "p. 4")
            self.assertEqual(
                p.edition, self.latest if role == "current" else self.older
            )
        public = {pid: p.public() for pid, p in selected.items()}
        self.assertEqual(ps.cpi_rollover_evidence(self.question, self.end, public), ids)
        from evaluations.financegym_v2 import batch_recovery, workflow
        from scripts.disney_hulu_case import CaseError

        task = workflow.Task(self.question, self.end)
        original = workflow.comparison_context(task, selected)
        self.assertIn("annual_price_comparison", original)
        restored = {k: evidence.Passage(**v) for k, v in public.items()}
        self.assertEqual(
            batch_recovery.recovery_context(task, original, restored), original
        )
        self.assertNotIn(
            "annual_price_comparison",
            batch_recovery.recovery_context(task, {}, restored),
        )
        tampered = dict(restored)
        old = ids["comparison"]
        tampered[old] = replace(restored[old], text=self.text)
        with self.assertRaisesRegex(CaseError, "Recovery CPI inputs"):
            batch_recovery.recovery_context(task, original, tampered)
        changed = replace(selected[ids["comparison"]], text=self.text)
        self.assertFalse(
            ps.cpi_rollover_evidence(
                self.question, self.end, {**selected, ids["comparison"]: changed}
            )
        )
        prior = public[ids["comparison"]]
        for wrong in (
            {"publisher": "Other"},
            {"title": public[ids["current"]]["title"]},
            {"available": "2023-05-13"},
            {"locator": "p. 3"},
            {"text": self.text.replace("CPI-U", "CPI-W")},
            {"text": self.text + self.adjacent},
            {
                "text": self.text.replace(
                    "prior to seasonal adjustment", "after adjustment"
                )
            },
        ):
            altered = {**public, ids["comparison"]: {**prior, **wrong}}
            self.assertFalse(ps.cpi_rollover_evidence(self.question, self.end, altered))
        self.assertFalse(
            ps.cpi_rollover_evidence(self.question, self.end, {**public, "P99": prior})
        )

    def test_wrong_edition_future_or_missing_page_witness_cannot_supply_companion(self):
        pdf = self.pdfs[self.older]
        self.assertIsNone(gateway.direct_edition(self.latest, self.end, pdf))
        self.assertIsNone(gateway.direct_edition(self.older, "2023-05-11", pdf))
        row = gateway.direct_edition(self.older, self.end, pdf)
        for text in (self.text.replace("CPI-U", "CPI-W"), self.text + " " + self.text):
            bad = sample_pdf("D:20230511100000-04'00'", self.prior, text)
            rows = evidence.pdf_passages({**row, "sha256": evidence.digest(bad)}, bad)
            self.assertFalse(ps.cpi_release_passages(rows, self.end, self.periods))
        rows = evidence.pdf_passages({**row, "sha256": evidence.digest(pdf)}, pdf)
        stripped = [replace(p, page_views=()) for p in rows]
        self.assertFalse(ps.cpi_release_passages(stripped, self.end, self.periods))
        self.assertFalse(ps.cpi_release_passages(rows, "2023-05-11", self.periods))
