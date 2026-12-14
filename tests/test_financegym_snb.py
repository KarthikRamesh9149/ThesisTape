"""Synthetic Swiss assessments exercise discovery and the real PDF receipt gate."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from evaluations.financegym_v2 import evidence, gateway, web_session
from evaluations.financegym_v2 import publisher_search as ps
from tests.test_financegym_fed_projections import pdf

Q = "Compare the March and June 2021 SNB monetary policy assessments. Will the September assessment change course?"
DAY = "2021-06-30"
ROOT = "/publications/communication/press-releases"
EARLY = ROOT + "/2021/pre_20210322"
LATE = ROOT + "-restricted/pre_20210617"


def index(*paths):
    return "".join(
        f'<a href="/en{p}">ignored discovery text</a>' for p in paths
    ).encode()


def url(path):
    return (
        "https://www.snb.ch/public/asset/en/www-snb-ch"
        + path
        + "/publications0_en/"
        + path.split("/")[-1]
        + ".en.pdf"
    )


def cover(when):
    return (
        f"Press release Page 1/3 Communications Office Zurich, {when} Monetary policy assessment of {when} "
        "Swiss National Bank leaves SNB policy rate unchanged at 1.2% The Swiss National Bank is keeping its rate at 1.2%. "
        "The SNB is active in the foreign exchange market. "
        "The new conditional inflation forecast puts average annual inflation at 1.1% for the year. "
        "The forecast is based on the assumption that the SNB policy rate is 1.2%. Global economic growth remains moderate."
    )


def release(when):
    return pdf(cover(when), mod="D:20210320120000+01'00'")


def sample():
    return {
        ps.SNB_INDEX: index(LATE, EARLY, LATE),
        url(EARLY): release("22 March 2021"),
        url(LATE): release("17 June 2021"),
    }


class Assessments(TestCase):
    def test_retrospective_comparison_can_follow_a_question_about_the_decision(self):
        history = (
            "How did the Swiss National Bank’s December 2023 assessment change the case for holding interest rates steady? "
            "Compare its 2024 inflation forecast with September’s and weigh near-term price pressures against demand. "
        )
        for future in (
            "Is the SNB policy rate likely to be unchanged at the March 2024 decision?",
            "Will the SNB change rates in March 2024?",
            "How likely is a policy change in March 2024?",
        ):
            self.assertEqual(
                ps.snb_periods(history + future, "2023-12-15"), ("2023-09", "2023-12")
            )

    def test_explicit_comparison_only(self):
        self.assertEqual(ps.snb_periods(Q, DAY), ("2021-03", "2021-06"))
        self.assertEqual(
            ps.snb_periods(
                "How did the Swiss National Bank policy rate change from Q1 to Q2 2021?",
                DAY,
            ),
            ("2021-03", "2021-06"),
        )
        dated = "Compare SNB assessments of 22 March 2021 and June 17, 2021."
        self.assertEqual(ps.snb_periods(dated, DAY), ("2021-03-22", "2021-06-17"))
        self.assertFalse(ps.snb_periods(dated, "2021-06-16"))
        for bad in (
            Q.replace("SNB", "ECB"),
            Q.replace(" and June", ""),
            Q.replace("2021", ""),
            Q.replace("March", "June"),
            Q.replace("March", "31 June"),
            Q.replace("March", "March, September"),
        ):
            self.assertFalse(ps.snb_periods(bad, DAY))
        self.assertFalse(ps.snb_periods(Q, "2021-05-31"))

    def test_strict_public_index_and_paths(self):
        periods = ps.snb_periods(Q, DAY)
        fake = index(
            EARLY,
            LATE,
            LATE,
            LATE + "?fake",
            EARLY.replace("/2021/", "/2020/"),
            LATE.replace("20210617", "20210911"),
        )
        self.assertEqual(ps.snb_links(fake, periods, DAY), (url(EARLY), url(LATE)))
        self.assertEqual(ps.snb_links(fake, periods, "2021-06-16"), (url(EARLY),))
        self.assertFalse(
            ps.snb_links(index(EARLY, EARLY.replace("0322", "0323")), periods, DAY)
        )
        self.assertFalse(
            ps.snb_links(
                b'<a href="https://attacker.example/en' + EARLY.encode() + b'">bad</a>',
                periods,
                DAY,
            )
        )
        for bad in (
            url(EARLY).replace("ch/", "ch.invalid/"),
            url(EARLY) + "?x",
            url(LATE) + "#anything",
            url(EARLY).replace("https:", "http:"),
            url(EARLY).replace("0322", "0323", 1),
            url(EARLY).replace("/2021/", "/2020/"),
            url(LATE).replace(".en.pdf", ".de.pdf"),
            url(LATE).replace("0617", "0631"),
        ):
            self.assertIsNone(ps.macro_lead(bad, DAY))

    def test_each_printed_date_timestamp_hash_and_page_are_required(self):
        raw = sample()[url(LATE)]
        row = gateway.direct_edition(url(LATE), DAY, raw)
        self.assertEqual(row["available"], "2021-06-17")
        self.assertIsNone(gateway.direct_edition(url(LATE), "2021-06-16", raw))
        for bad in (
            cover("16 June 2021"),
            cover("17 June 2021").replace("17 June", "16 June", 1),
            cover("17 June 2021").replace("Monetary policy assessment", "Statement"),
            cover("17 June 2021").replace("Swiss National Bank", "Other Bank"),
        ):
            self.assertIsNone(gateway.direct_edition(url(LATE), DAY, pdf(bad)))
        for wrong in (
            raw + b"x",
            pdf(cover("17 June 2021"), mod="D:20210618000000+02'00'"),
        ):
            with self.assertRaises(ValueError):
                evidence.pdf_passages(
                    {
                        **row,
                        "sha256": evidence.digest(
                            raw if wrong.startswith(raw) else wrong
                        ),
                    },
                    wrong,
                )

    def test_two_queries_share_one_index_and_two_dated_editions(self):
        docs = sample()
        calls = []

        def fetch(link, **limits):
            calls.append(link)
            return docs[link]

        task = SimpleNamespace(question=Q, cutoff=DAY)
        extra = url(EARLY.replace("20210322", "20210323"))
        with (
            TemporaryDirectory() as directory,
            patch.object(gateway, "candidates", return_value=[extra, url(EARLY)]),
        ):
            reader = gateway.PublicGateway(task, directory, None, http=fetch)
            for query in ("decisions", "forecast changes", "decisions"):
                record = reader._publisher_record(
                    SimpleNamespace(query=query), {"sources": []}, DAY
                )
                self.assertEqual(calls, [ps.SNB_INDEX, url(EARLY), url(LATE)])
                self.assertEqual(len(record["entries"]), 2)
            cache = gateway.PublicGateway(task, directory, None, http=fetch)
            fresh = cache._publisher_record(
                SimpleNamespace(query="FX stance"), {"sources": []}, DAY
            )
            self.assertEqual(fresh["entries"], record["entries"])
            self.assertEqual(calls, [ps.SNB_INDEX, url(EARLY), url(LATE)])
            self.assertFalse(fresh["lookups"])
            rows = [p for row in record["entries"] for p in cache._saved_pdf(row, DAY)]
            packet = web_session.restore_passages(
                {
                    "passages": [p.public() for p in rows],
                    "pdf_page_witnesses": web_session.page_witnesses(rows),
                },
                DAY,
            )
            chosen = list(ps.macro_context(packet, Q, DAY, {}, 3000))
            for link in (url(EARLY), url(LATE)):
                body = " ".join(p.text for p in chosen if p.edition == link)
                self.assertIn("average annual inflation", body)
                self.assertIn("assumption that the SNB policy rate", body)
                self.assertIn("foreign exchange market", body)
                self.assertIn("Swiss National Bank leaves", body)
            self.assertTrue(all(p.text in p.page_views[0] for p in chosen))
            self.assertFalse(
                list(
                    ps.macro_context(
                        [replace(p, page_views=()) for p in packet], Q, DAY, {}, 3000
                    )
                )
            )
            self.assertFalse(list(ps.macro_context(packet, Q, DAY, {}, 10)))
            self.assertFalse(
                list(ps.macro_context(packet, Q, DAY, dict(enumerate(chosen)), 3000))
            )
            first = record["entries"][0]
            (Path(directory) / (first["sha256"] + ".pdf")).write_bytes(docs[url(LATE)])
            with self.assertRaises(ValueError):
                cache._saved_pdf(first, DAY)
