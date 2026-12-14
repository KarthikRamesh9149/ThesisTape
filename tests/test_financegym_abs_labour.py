"""Synthetic archive controls for dated ABS Labour Force evidence selection."""

import unittest
from dataclasses import replace
from hashlib import sha256
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from evaluations.financegym_v2 import evidence, gateway, web_session
from evaluations.financegym_v2 import publisher_search as ps
from scripts.focused_archive import anchored
from scripts.temporal_web import article

QUESTION = "What do Australian jobs and participation in November 2022 say about labour demand? Will unemployment rise next month?"
DAY = "2022-12-15"
STAMP = "20221215102516"
BASE = "https://www.abs.gov.au/"
TITLE = "Labour Force, Australia, November 2022 | Australian Bureau of Statistics"
NEWS = "Unemployment rises in November | Australian Bureau of Statistics"
MONTHLY = "In seasonally adjusted terms, in November 2022:"
TREND = "In trend terms, in November 2022:"
GROUPS = [
    TREND,
    "unemployment rate remained at 3.8%.",
    "participation rate increased to 62.2%.",
    "employment increased to 10,223,400.",
    "underemployment rate remained at 7.8%.",
    "monthly hours worked increased to 1,877 million.",
    MONTHLY,
    "unemployment rate increased to 3.9%.",
    "participation rate increased to 62.3%.",
    "employment increased to 10,233,500.",
    "underemployment rate increased to 7.9%.",
    "monthly hours worked remained at 1,880 million.",
    "Other estimates by state and region",
    "participation rate decreased to 51.2%.",
]
DETAILS = [
    "The seasonally adjusted unemployment rate rose 0.1 percentage points to 3.9 per cent in November.",
    "With employment rising by around 11,000 people and the number of unemployed growing by 9,000 people, participation increased.",
    "Higher employment and unemployment in November saw the participation rate up by 0.1 percentage point.",
    "Seasonally adjusted monthly hours worked remained steady between October and November.",
    "The seasonally adjusted underemployment rate rose 0.1 percentage points to 7.9 per cent in November 2022.",
    "The trend underemployment rate remained at 7.8 per cent.",
]


def capture(news=False, blocks=None, stamp=STAMP):
    title = NEWS if news else TITLE
    path = (
        "media-centre/media-releases/unemployment-rises-november"
        if news
        else "statistics/labour/employment-and-unemployment/labour-force-australia/nov-2022"
    )
    blocks = blocks if blocks is not None else (DETAILS if news else GROUPS)
    body = "".join(f"<p>{line}</p>" for line in blocks)
    raw = f"<html><title>{title}</title><body>{body}</body></html>".encode()
    url = "https://web.archive.org/web/" + stamp + "/" + BASE + path
    return raw, {
        "url": url,
        "kind": "wayback",
        "title": title,
        "available": DAY,
        "blocks": [blocks[0]],
        "proof": {
            "capture": stamp,
            "original_url": BASE + path,
            "original_sha256": sha256(raw).hexdigest(),
        },
    }


def context(pairs, question=QUESTION, cutoff=DAY, fallback=False):
    captured, originals, sources = {}, {}, []
    for raw, doc in pairs:
        url = doc["url"].partition("#:~:text=")[0]
        sources.append(doc)
        if fallback:
            ps.remember_abs_capture(
                captured, url.replace("/https:", "id_/https:"), raw, question, cutoff
            )
        else:
            originals[url, sha256(raw).hexdigest()] = article(raw)[1]
    return ps.abs_release_context(
        SimpleNamespace(originals=originals),
        captured,
        {"request": {"max_date": cutoff}, "sources": sources},
        question,
        cutoff,
    )


class ABSLabour(unittest.TestCase):
    def test_verified_sections_survive_selection_and_original_replay(self):
        pairs = [capture(), capture(True)]
        passages = context(pairs)
        self.assertEqual(passages, context(pairs, fallback=True))
        self.assertEqual(len(passages), 7)
        self.assertTrue(
            all(p.url.startswith(p.edition + "#:~:text=") for p in passages)
        )
        packet = web_session.restore_passages(
            {"passages": [p.public() for p in passages]}, DAY
        )
        first = evidence.select(packet, [QUESTION], DAY, limit=1)
        selected = evidence.find_primary(first, packet, QUESTION, DAY)
        joined = [*first.values(), *selected.values()]
        self.assertEqual(set(joined), set(passages))
        monthly = next(p.text for p in joined if p.text.startswith(MONTHLY))
        trend = next(p.text for p in joined if p.text.startswith(TREND))
        self.assertIn("1,880 million", monthly)
        self.assertIn("1,877 million", trend)
        self.assertNotIn("1,877 million", monthly)
        self.assertNotIn("3.9%", trend)
        self.assertNotIn("51.2%", monthly)
        self.assertTrue(set(DETAILS[:5]) <= {p.text for p in joined})
        self.assertFalse(list(ps.macro_context(packet, QUESTION, DAY, first, 30)))
        self.assertFalse(
            list(ps.macro_context(packet, QUESTION, DAY, dict(enumerate(joined)), 3600))
        )

    def test_identical_bullets_stay_in_each_separately_dated_section(self):
        blocks = [
            value.replace("3.9%", "3.8%").replace(
                "increased to 3.8%", "remained at 3.8%"
            )
            for value in GROUPS
        ]
        rows = context([capture(blocks=blocks)], fallback=True)
        self.assertEqual(len(rows), 2)
        self.assertTrue(
            all("unemployment rate remained at 3.8%." in p.text for p in rows)
        )

    def test_repeated_chart_heading_is_distinct_from_a_second_full_panel(self):
        brief = GROUPS + [TREND, GROUPS[1]]
        complete = GROUPS + [TREND, *GROUPS[1:4]]
        self.assertEqual(len(context([capture(blocks=brief)], fallback=True)), 2)
        partial = context([capture(blocks=complete)], fallback=True)
        self.assertEqual(len(partial), 1)
        self.assertTrue(partial[0].text.startswith(MONTHLY))

    def test_no_wrong_period_or_fake_or_changed_capture(self):
        raw, doc = capture()
        for wrong in (
            QUESTION.replace("November", "October"),
            QUESTION.replace("2022", "2021"),
            QUESTION.replace("Australian", "Canadian"),
            QUESTION.replace("November 2022", "November 2022 and October 2022"),
            QUESTION.replace("November 2022", "November"),
        ):
            self.assertFalse(context([(raw, doc)], wrong))
        self.assertFalse(context([(raw, doc)], cutoff="2022-12-14"))
        for other in (
            doc["url"].replace("www.abs.gov.au", "www.abs.gov.au.example.org"),
            doc["url"].replace("nov-2022", "oct-2022"),
            doc["url"].replace("https://www.abs", "http://www.abs"),
            doc["url"].replace(STAMP, "20221216102516"),
            doc["url"].replace(STAMP, "20221115102516"),
            doc["url"] + "?version=new",
        ):
            self.assertFalse(context([(raw, {**doc, "url": other})]))
        self.assertFalse(context([(raw + b"x", doc)], fallback=True))
        self.assertFalse(
            context([(raw, {**doc, "title": TITLE.replace("2022", "2021")})])
        )
        self.assertFalse(context([(raw, doc)], cutoff="2022-12-01", fallback=True))
        once = context([(raw, doc)])
        self.assertEqual(once, context([(raw, anchored(doc, GROUPS[1])), (raw, doc)]))
        self.assertFalse(context([capture(blocks=[MONTHLY, GROUPS[1], GROUPS[2]])]))

    def test_existing_packet_month_fallback_and_new_titles_are_not_evidence(self):
        rows = context([capture(True)])
        self.assertEqual(len(list(ps.macro_context(rows, QUESTION, DAY, {}, 3600))), 5)
        self.assertFalse(list(ps.macro_context(rows[:3], QUESTION, DAY, {}, 3600)))
        for updates in (
            {"publisher": "other.example"},
            {"kind": "wikimedia_revision"},
            {"available": "2022-12-14"},
            {"url": "https://example.org"},
            {"title": NEWS.replace("November", "October")},
        ):
            altered = [replace(p, **updates) for p in rows]
            self.assertFalse(list(ps.macro_context(altered, QUESTION, DAY, {}, 3600)))
        wrong = [t.replace("November 2022", "November 2021") for t in DETAILS]
        self.assertFalse(context([capture(True, wrong)]))

    def test_gateway_uses_already_received_bytes_and_checks_digest(self):
        raw, doc = capture()
        calls = []

        def http(url, **limits):
            calls.append(url)
            return raw

        task = SimpleNamespace(question=QUESTION, cutoff=DAY)
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        abc = gateway.PublicGateway(task, scratch.name, None, http=http)
        raw_url = doc["url"].replace("/https:", "id_/https:")
        self.assertEqual(abc._read_archive(raw_url), raw)
        found = {"request": {"max_date": DAY}, "sources": [doc]}
        result = ps.abs_release_context(
            abc.archive, abc.abs_captures, found, QUESTION, DAY
        )
        self.assertEqual(len(result), 2)
        self.assertEqual(calls, [raw_url])
        self.assertEqual(abc.abs_captures[doc["url"]], raw)
        abc.abs_captures[doc["url"]] += b"x"
        self.assertEqual(
            ps.abs_release_context(abc.archive, abc.abs_captures, found, QUESTION, DAY),
            [],
        )
        self.assertFalse(ps.abs_release_context(abc.archive, {}, found, QUESTION, DAY))
