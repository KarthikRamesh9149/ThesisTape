import gzip
import json
from base64 import b32encode
from dataclasses import replace
from hashlib import sha1
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from evaluations.financegym_v2 import federal_register
from evaluations.financegym_v2 import trade_fact_sheets as sheet
from evaluations.financegym_v2.evidence import day, digest, find_primary, select
from evaluations.financegym_v2.gateway import PublicGateway
from evaluations.financegym_v2.web_session import WebSession, restore_passages
from evaluations.financegym_v2.workflow import Task, core
from scripts.disney_hulu_case import CaseError

FIXTURE = Path(__file__).with_name("fixtures") / "white-house-trade"
QUESTION = "Which US tariffs on imports from Canada, Mexico and China were announced, and which rate applies to Canadian energy?"
CUTOFF = "2025-02-03"


class TradeSheetTests(TestCase):
    def test_signed_schedule_fills_a_missing_date_in_the_same_dated_gateway(self):
        question = "When would the United States decision on the additional duty for imported automobiles and auto parts take effect?"
        self.assertIn("auto parts", federal_register.search_term(question))
        self.assertIsNone(
            federal_register.search_term(
                "What additional duties do US steel company directors owe shareholders?"
            )
        )
        origin = (
            "https://www.whitehouse.gov/presidential-actions/2025/03/"
            "adjusting-imports-of-automobiles-and-autombile-parts-into-the-united-states/"
        )
        row = ["20250327001456", origin, "OW75W6TLP3TZBZIZS5IFXQWDC5WNKC4P"]
        raw = (FIXTURE / "automobiles-20250327.html.gz").read_bytes()
        self.assertEqual(
            digest(raw),
            "1e6886ed6247bd38073045e585febedf5e8fdc0b05c59c921cf8f9da2aacc6c2",
        )
        urls = []

        def fetch(url, *, max_bytes):
            urls.append(url)
            if url.startswith(sheet.INDEX):
                params = parse_qs(urlsplit(url).query)
                self.assertEqual(params["to"], ["20250331235959"])
                if params["url"] == [
                    "www.whitehouse.gov/presidential-actions/2025/03/*"
                ]:
                    return json.dumps([sheet.FIELDS, row]).encode()
                return b"[]"
            self.assertEqual(
                url, "https://web.archive.org/web/20250327001456id_/" + origin
            )
            return raw

        rows, originals, errors = sheet.search(question, "2025-03-31", fetch, self.root)
        self.assertFalse(errors)
        self.assertEqual(len([u for u in urls if "id_/" in u]), 1)
        self.assertEqual({p.locator for p in rows}, {sheet.ACTION_LOCATOR})
        selected = find_primary({}, rows, question, "2025-03-31", chars=750)
        self.assertTrue(
            any(
                "April 3, 2025, for automobiles" in p.text
                and "no later than May 3, 2025" in p.text
                for p in selected.values()
            )
        )
        health = [
            {
                "source": sheet.HEALTH,
                "reader_version": sheet.READER_VERSION,
                "question": question,
                "originals": originals,
            }
        ]
        sheet.verify_originals(rows, health, "2025-03-31", self.root)
        for version in [1, 3, True]:
            with self.subTest(version=version), self.assertRaises(ValueError):
                sheet.read_capture(question, "2025-03-31", row, raw, version=version)
        with self.assertRaisesRegex(CaseError, "excerpts differ"):
            sheet.verify_originals(rows[1:], health, "2025-03-31", self.root)

    def test_nonnumeric_exemption_keeps_its_product_and_original_scope(self):
        origin = (
            "https://www.whitehouse.gov/fact-sheets/2025/06/fact-sheet-steel-tariffs/"
        )
        statement = "Some steel inputs are excluded from the proposed tariff."
        other = "Solar tariffs from China will rise to 50%."
        raw = (
            f'<html><head><link rel="canonical" href="{origin}"><title>Fact Sheet: Steel tariffs</title></head>'
            f"<body><p>{statement}</p><p>{other}</p></body></html>"
        ).encode()
        row = [
            "20250603235959",
            origin,
            b32encode(sha1(raw, usedforsecurity=False).digest()).decode(),
        ]
        rows = sheet.read_capture(
            "What are the US tariffs and exemptions for steel imports from China?",
            "2025-06-05",
            row,
            raw,
        )
        self.assertEqual([p.text for p in rows], [statement])

    def setUp(self):
        self.index = (FIXTURE / "february-2025-cdx.json").read_bytes()
        self.raw = (FIXTURE / "north-america-20250202.html.gz").read_bytes()
        self.row = next(
            r for r in json.loads(self.index)[1:] if r[0] == "20250202011935"
        )
        self.calls = []
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def fetch(self, url, *, max_bytes):
        self.calls.append(url)
        if url.startswith(sheet.INDEX):
            params = parse_qs(urlsplit(url).query)
            self.assertEqual(params["to"], ["20250203235959"])
            self.assertEqual(params["from"], ["20250201"])
            self.assertEqual(
                params["url"], ["www.whitehouse.gov/fact-sheets/2025/02/*"]
            )
            raw = self.index
        else:
            self.assertEqual(
                url, "https://web.archive.org/web/" + self.row[0] + "id_/" + self.row[1]
            )
            raw = self.raw
        self.assertLessEqual(len(raw), max_bytes)
        return raw

    def test_original_digest_general_and_exception_in_actual_gateway_and_replay(self):
        self.assertEqual(
            digest(self.raw),
            "d12166152121134757162d9c35189365dab388cd80caacde9fa5362b91931ec5",
        )
        self.assertEqual(
            digest(self.index),
            "839ae92be5825495071b5b06dec6aeb4d39d775e21241e48db14058bbe0c085c",
        )
        t = Task(QUESTION, CUTOFF)
        session = WebSession(t, self.root)
        gateway = session.gateway = PublicGateway(
            t, self.root, self.root, http=self.fetch
        )
        gateway.library, gateway.federal_register_search = [], ([], {})
        jobs = [core.Search(query=QUESTION, titles=[], filing_terms="")]
        record = {
            "corpus_sha256": session.policy,
            "ticket": {"cutoff": CUTOFF, "question": QUESTION},
        }
        with (
            patch.object(
                gateway,
                "_archive_search",
                return_value={
                    "request": {"max_date": CUTOFF},
                    "sources": [],
                    "service_failures": {},
                },
            ),
            patch.object(
                gateway,
                "_publisher_record",
                return_value={"entries": [], "failures": {}, "lookups": {}},
            ),
            patch.object(gateway, "_quarterly_filing", return_value=[]),
        ):
            rows = session.bind(record, lambda: None)(jobs, CUTOFF)
            self.assertEqual(session.bind(record)(jobs, CUTOFF), rows)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual({p.available for p in rows}, {"2025-02-02"})
        self.assertTrue(all(p.url.startswith(p.edition + "#:~:text=") for p in rows))
        ranked = select(rows, [QUESTION], CUTOFF)
        context = [
            *ranked.values(),
            *find_primary(ranked, rows, QUESTION, CUTOFF).values(),
        ]
        self.assertTrue(
            any(
                "25% additional tariff on imports from Canada and Mexico" in p.text
                for p in context
            )
        )
        self.assertTrue(
            any(
                "Energy resources from Canada will have a lower 10% tariff" in p.text
                for p in context
            )
        )
        (saved,) = self.root.glob("fact-sheet-*.bin")
        saved.write_bytes(self.raw + b" ")
        with self.assertRaisesRegex(CaseError, "bytes changed"):
            session.bind(record)(jobs, CUTOFF)

    def test_capture_cannot_move_across_cutoff_origin_or_canonical(self):
        future = ["20250204000000", self.row[1], self.row[2]]
        wrong_origin = self.row[1].replace("imposes-tariffs", "changes-tariffs")
        for row in [
            future,
            ["20250230010101", *self.row[1:]],
            [
                self.row[0],
                self.row[1].replace("www.whitehouse.gov", "another.example"),
                self.row[2],
            ],
            [self.row[0], self.row[1].replace("2025/02/", "2025/03/"), self.row[2]],
            [self.row[0], self.row[1] + "?v=2", self.row[2]],
            [self.row[0], wrong_origin, self.row[2]],
            [*self.row[:2], "A" * 32],
        ]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                sheet.read_capture(QUESTION, CUTOFF, row, self.raw)
        self.assertIsNone(
            sheet.capture_identity(
                "20240510010000",
                "https://www.whitehouse.gov/briefing-room/statements-releases/2024/05/11/fact-sheet-one/",
                day("2024-05-30"),
            )
        )
        poisoned = json.loads(self.index)
        poisoned.insert(1, future)
        self.index = json.dumps(poisoned).encode()
        rows, originals, _ = sheet.search(QUESTION, CUTOFF, self.fetch)
        self.assertEqual(len(originals), 1)
        self.assertTrue(all("20250204" not in p.url for p in rows))
        self.assertFalse(any("20250204000000id_" in u for u in self.calls))

    def test_archive_authenticates_compressed_and_uncompressed_payloads_and_bounds_inflation(
        self,
    ):
        body = gzip.decompress(self.raw)
        checksum = b32encode(sha1(body, usedforsecurity=False).digest()).decode()
        with self.assertRaisesRegex(ValueError, "differs"):
            sheet.read_capture(QUESTION, CUTOFF, self.row, body)
        self.assertEqual(
            sheet.read_capture(QUESTION, CUTOFF, self.row, self.raw),
            sheet.read_capture(QUESTION, CUTOFF, [*self.row[:2], checksum], self.raw),
        )
        large = gzip.compress(b"x" * (sheet.MAX_HTML + 1))
        with self.assertRaises(ValueError):
            sheet.read_capture(
                QUESTION,
                CUTOFF,
                [
                    *self.row[:2],
                    b32encode(sha1(large, usedforsecurity=False).digest()).decode(),
                ],
                large,
            )

    def test_verify_rejects_an_altered_passage_missing_origin_and_other_sectors(self):
        rows, sources, errors = sheet.search(QUESTION, CUTOFF, self.fetch, self.root)
        self.assertFalse(errors)
        health = [{"source": sheet.HEALTH, "question": QUESTION, "originals": sources}]
        with self.assertRaisesRegex(CaseError, "excerpts differ"):
            sheet.verify_originals(
                [replace(rows[0], text="An unsupported rate of 95%."), *rows[1:]],
                health,
                CUTOFF,
                self.root,
            )
        with self.assertRaisesRegex(CaseError, "excerpts differ"):
            restore_passages(
                {"passages": [p.public() for p in rows], "search_health": []},
                CUTOFF,
                self.root,
            )
        self.assertFalse(
            sheet.in_scope(
                "Solar tariffs on imports from China increased to 50%.",
                sheet.subjects("US semiconductor tariffs on China"),
            )
        )
        self.assertFalse(
            sheet.operative(
                rows,
                "Which US semiconductor tariff applied to China?",
                day(CUTOFF),
                750,
            )
        )
        self.assertEqual(
            sheet.search(
                "What is Canadian GDP?", CUTOFF, lambda *_: self.fail("network call")
            ),
            ([], [], {}),
        )
