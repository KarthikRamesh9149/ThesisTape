import json
import unittest
from dataclasses import replace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from evaluations.financegym_v2 import cma_documents as c
from evaluations.financegym_v2.evidence import Passage

NEWS = "https://www.gov.uk/government/news/cma-blocks-north-and-south-merger"
WEB = "https://web.archive.org/web/"
QUESTION = "What did the CMA decide on the North and South merger?"
DATE = "2022-06-01"
REDIRECT = "20220601230000"
STAMP = "20220531095900"
BODY = b"""<title>CMA blocks North and South merger</title>
<p>The CMA has blocked this merger after a detailed inquiry.</p>
<p>The merging firms are the closest competitors at a national and local level.</p>
<p>It found no effective way of fixing the loss of competition.</p>
<p>Motorists at over 123 locations could pay more.</p>
<p>The inquiry weighed promised price cuts against the likely price rises.</p>"""
ASSET = "https://assets.publishing.service.gov.uk/media/" + 24 * "a" + "/one.pdf"
CASE = "https://www.gov.uk/cma-cases/merger"


def raw(stamp):
    return WEB + stamp + "id_/" + NEWS


def directory(*rows):
    return json.dumps([["timestamp", "original"], *rows]).encode()


class Recovery(unittest.TestCase):
    def setUp(self):
        self.history = []
        self.reply = directory([STAMP, NEWS])
        self.body = BODY
        self.cache = {}
        self.http = c.capture_reader(self.transport)

    def transport(self, url, *, max_bytes):
        self.history.append(url)
        if url == raw(REDIRECT):
            raise HTTPError(
                url, 302, "redirect", {"Location": "https://example.org/future"}, None
            )
        if url.startswith("https://web.archive.org/cdx/search/cdx?"):
            self.assertEqual(max_bytes, 30000)
            params = parse_qs(urlsplit(url).query)
            self.assertEqual(params["url"], [NEWS])
            self.assertEqual(params["to"], ["20220601"])
            self.assertEqual(params["from"], ["20220530"])
            self.assertEqual(params["filter"], ["statuscode:200"])
            return self.reply
        if url.startswith(WEB) and url.endswith("id_/" + NEWS):
            self.assertEqual(max_bytes, 2500000)
            return self.body
        self.fail(url)

    def start(self):
        with self.assertRaises(HTTPError):
            self.http(raw(REDIRECT))

    def query(self, cutoff=DATE):
        return c.documents([], QUESTION, cutoff, self.http, self.cache)

    def test_identity_cutoff_cache_and_no_cross_case_leak(self):
        self.assertEqual(self.query(), ([], {}))
        self.start()
        self.assertEqual(self.query("2022-05-31"), ([], {}))
        self.assertEqual(
            c.documents(
                [],
                "What did the CMA decide about Mercury and Mars?",
                DATE,
                self.http,
                {},
            ),
            ([], {}),
        )
        self.reply = directory(
            [REDIRECT, NEWS],
            [STAMP, NEWS],
            [STAMP, NEWS],
            ["20220602230000", NEWS],
            ["20220601120000", NEWS + "-wrong"],
        )
        rows, errors = self.query()
        self.assertFalse(errors)
        self.assertEqual(len(rows), 5)
        for i, row in enumerate(rows, 1):
            self.assertIn(row.text.encode(), BODY)
            self.assertEqual(row.edition, WEB + STAMP + "/" + NEWS)
            self.assertEqual(row.available, "2022-05-31")
            self.assertEqual(row.locator, f"archived paragraph {i}")
            self.assertTrue(c.release_paragraph(row, DATE))
        self.assertEqual((rows, errors), self.query())
        self.assertEqual(len(self.history), 3)
        self.assertEqual(self.history[-1], raw(STAMP))
        self.assertEqual(
            c.documents([], QUESTION, DATE, c.capture_reader(self.transport), {}),
            ([], {}),
        )

    def test_no_substitution_on_bad_directory(self):
        self.start()
        for reply in [
            b"wrong",
            b" " * 30001,
            b"{}",
            b"[]",
            b'["timestamp","original"]',
            directory(*([[STAMP, NEWS]] * 31)),
            directory(
                ["20220601010000", NEWS + "?new"],
                [STAMP, NEWS.upper()],
                [STAMP, NEWS.replace("https", "http")],
                ["20220602000000", NEWS],
                ["20220529000000", NEWS],
                ["20220530999999", NEWS],
                ["2022053110000", NEWS],
                [None, NEWS],
                [[], NEWS],
                [],
                {},
                None,
                [REDIRECT, NEWS],
            ),
        ]:
            self.reply = reply
            self.cache.clear()
            rows, errors = self.query()
            self.assertFalse(rows)
            self.assertTrue(errors)
        self.assertEqual(len([u for u in self.history if "id_/" in u]), 1)

    def test_reject_malformed_changed_oversized_or_redirected_edition_and_bound_reads(
        self,
    ):
        self.start()
        for body in [
            b"",
            b"%PDF-",
            BODY + b"x" * 2500000,
            BODY.replace(b"South", b"Another"),
            BODY.replace(b"CMA", b"XYZ"),
        ]:
            self.body = body
            self.cache.clear()
            self.http = c.capture_reader(self.transport)
            self.start()
            self.assertFalse(self.query()[0])
        self.reply = directory(*[[str(20220601120000 + i), NEWS] for i in range(8)])
        self.cache.clear()
        before = len(self.history)
        self.query()
        self.query()
        self.assertEqual(len(self.history) - before, 3)

    def test_new_paragraphs_do_not_inherit_another_text_anchor_or_unrelated_case(self):
        self.start()
        news = self.query()[0][0]
        anchored = replace(news, url=news.edition + "#:~:text=blocked")
        rows, _ = c.documents([anchored], QUESTION, DATE, self.http, {})
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(r.url == news.edition for r in rows))
        for changed in [replace(news, title="other"), replace(news, text="unrelated")]:
            with patch.object(c, "archived") as archived:
                rows, errors = c.documents(
                    [changed],
                    QUESTION,
                    DATE,
                    lambda *a, **k: BODY + b'<a href="/cma-cases/a">See here</a>',
                    {},
                )
                self.assertTrue(errors)
                self.assertFalse(rows)
                archived.assert_not_called()

    def test_new_release_remains_available_alongside_an_older_provisional_index(self):
        self.start()
        news = self.query()[0][0]
        earlier = WEB + "20220531090000/" + CASE
        lead = Passage(
            "Case",
            earlier,
            earlier,
            "www.gov.uk",
            "2022-05-31",
            "wayback",
            "index",
            "Merger inquiry",
        )
        listing = f'<a href="{ASSET}">Summary of provisional findings</a>'.encode()

        def get(url, **kw):
            return listing if CASE in url else BODY

        with patch.object(c, "fetch_attachment", return_value=[]) as fetch:
            cache = {}
            c.documents([lead], QUESTION, DATE, get, cache)
            fetch.assert_called_once()
            fetch.reset_mock()
            rows, errors = c.documents([lead, news], QUESTION, DATE, get, cache)
            self.assertIn(CASE, errors)
            self.assertEqual(len(rows), 5)
            fetch.assert_not_called()

    def test_only_unambiguous_executive_summary_is_a_final_attachment(self):
        for heading, expected in [
            ("Final report", True),
            ("Provisional findings", False),
            ("Final report responses", False),
            ("Timetable", False),
        ]:
            p = c.Attachments()
            p.feed(
                f'<h2>{heading}</h2><a href="{ASSET}">Executive summary</a><h3>Submissions</h3><a href="{ASSET.replace("one", "two")}">Executive summary</a>'
            )
            p.close()
            self.assertEqual(list(p.links), [ASSET] if expected else [])


class AuditTests(unittest.TestCase):
    def test_cannot_pool_facts_between_spans_or_editions(self):
        from evaluations.financegym_v2.evaluator import archived_decisions as audit

        original = audit.ANNOUNCEMENTS["sports"][0]
        entry = {
            "kind": "wayback",
            "edition": WEB + STAMP + "/" + original,
            "available": "2022-05-31",
            "locator": "archived paragraph 1",
            "text": "43% of those surveyed",
        }
        latest = {
            **entry,
            "edition": WEB + REDIRECT + "/" + original,
            "available": DATE,
            "text": "surveyed customers",
        }
        self.assertEqual(audit.announcement([entry], "sports", DATE)["facts"], 1)
        separate = {**latest, "text": "43% of customers"}
        for writer in [
            [latest, separate],
            [entry, latest],
            [{**entry, "edition": entry["edition"] + "-wrong"}],
        ]:
            self.assertEqual(audit.announcement(writer, "sports", DATE)["facts"], 0)
        for stamp in ["20220531901234", "20220530121000"]:
            with self.assertRaises(ValueError):
                audit.announcement(
                    [{**entry, "edition": WEB + stamp + "/" + original}], "sports", DATE
                )
        with self.assertRaises(ValueError):
            audit.announcement([entry], "sports", "2022-05-30")

    def test_archived_reading_results_are_separate_from_scores(self):
        from pathlib import Path

        from evaluations.financegym_v2.evaluator import archived_decisions as audit
        from evaluations.financegym_v2.evidence import digest

        path = (
            Path(audit.__file__).resolve().parents[1]
            / "research/archived-decisions/report.json"
        )
        raw = path.read_bytes()
        self.assertEqual(
            digest(raw),
            "46a8ab37d87e4ef197cf4cb80093c01d33092655d9eaabc009f6f0fffc933502",
        )
        data = json.loads(raw)
        self.assertEqual(set(data["strict"]), set(audit.reach.PROBES))
        self.assertEqual(
            data["strict_writer_count"],
            sum(row["writer"]["full"] for row in data["strict"].values()),
        )
        self.assertFalse(data["strict"]["markets"]["writer"]["edition"])
        self.assertFalse(data["checks"]["old_results_carry_over"])
        self.assertEqual(data["checks"]["provider_calls"], 0)
        self.assertIsNone(data["independent_grade"])
        self.assertIsNone(data["report_generation"])
        for key, record in data["release_diagnostic"].items():
            test = record["injected_redirect"]
            proof = test["measurement"]
            self.assertEqual(
                proof["cold_sha256"], data["strict"][key]["receipt_sha256"]
            )
            self.assertNotEqual(proof["simulated_unavailable"], proof["alternate"])
            self.assertEqual(proof["alternate"], test["writer_from_replay"]["edition"])
            self.assertEqual(test["writer_from_replay"]["facts"], 5)
            self.assertEqual(record["fixed_input"]["before"]["facts"], 3)
            self.assertEqual(record["fixed_input"]["after"]["facts"], 5)
