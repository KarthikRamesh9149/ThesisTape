"""Private original page views survive live/replayed searches and never become prompt fields."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from evaluations.financegym_v2.evidence import Passage, digest
from evaluations.financegym_v2.web_session import WebSession, restore_passages
from evaluations.financegym_v2.workflow import Task
from scripts.disney_hulu_case import CaseError
from scripts.research_desk_agent import Search


class PageWitnessTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.task = Task("What happened to reported revenue?", "2020-12-31")
        self.ws = WebSession(self.task, Path(self.temp.name))
        self.row = Passage(
            "Issuer report",
            "https://issuer.example/report.pdf#page=4",
            "https://issuer.example/report.pdf",
            "Issuer",
            "2020-11-01",
            "publisher_pdf",
            "p. 4",
            "Sales rose",
            ("Sales rose by 5%.", "Sales rose 5%."),
        )
        self.record = {"corpus_sha256": self.ws.policy, "ticket": self.task.public()}
        self.jobs = [Search(query="annual sales", titles=[], filing_terms="")]
        self.gateway = Mock()
        self.gateway.health = []
        self.ws.gateway = self.gateway
        self.save = Mock()

    def capture(self, rows):
        self.gateway.return_value = rows
        return self.ws.bind(self.record, self.save)(self.jobs, self.task.cutoff)

    def test_both_originals_survive_live_and_replay_and_only_appear_once_in_receipt(
        self,
    ):
        rows = [self.row, replace(self.row, text="5%."), self.row]
        live = self.capture(rows)
        self.save.assert_called_once()
        (path,) = Path(self.temp.name).glob("*.json")
        raw = path.read_bytes()
        self.assertEqual(self.record["web_receipts"][path.stem], digest(raw))
        envelope = json.loads(raw)
        self.assertEqual(
            envelope["pdf_page_witnesses"],
            [{"indices": [0, 1, 2], "views": list(self.row.page_views)}],
        )
        self.assertFalse(any("page_views" in p for p in envelope["passages"]))
        self.ws.gateway = None
        replay = self.ws.bind(self.record)(self.jobs, self.task.cutoff)
        self.assertTrue(
            all(p.page_views == self.row.page_views for p in [*live, *replay])
        )
        self.assertIs(replay[0].page_views, replay[1].page_views)
        self.assertEqual(rows, replay)
        path.write_bytes(raw + b" ")
        with self.assertRaisesRegex(CaseError, "receipt changed"):
            self.ws.bind(self.record)(self.jobs, self.task.cutoff)

    def test_exact_legacy_receipt_replays_without_unverified_material(self):
        self.capture([replace(self.row, page_views=())])
        (path,) = Path(self.temp.name).glob("*.json")
        old = path.read_bytes()
        self.assertNotIn(b"pdf_page_witnesses", old)
        self.assertFalse(
            self.ws.bind(self.record)(self.jobs, self.task.cutoff)[0].page_views
        )
        self.assertEqual(path.read_bytes(), old)

    def test_web_session_can_expand_the_recorded_page_after_restart(self):
        from evaluations.financegym_v2.filing_context import (
            expand_filing_context,
            wire_chars,
        )

        line = "Net revenue, expenses and prior results were reported for the fiscal period. "
        pages = []
        for page_number in range(1, 20):
            words = ((line + str(page_number) + ". ") * 15).split()
            text = " ".join(words)
            base = replace(
                self.row,
                url=self.row.edition + f"#page={page_number}",
                locator=f"p. {page_number}",
                page_views=(text,),
            )
            pages.extend(
                [
                    replace(base, text=" ".join(words[:95])),
                    replace(base, text=" ".join(words[60:150])),
                ]
            )
        live = self.capture(pages)
        replay = self.ws.bind(self.record)(self.jobs, self.task.cutoff)
        initial = {"P1": live[0], "P2": live[1]}
        legacy = expand_filing_context(
            initial,
            [replace(p, page_views=()) for p in pages],
            self.task.question,
            self.task.cutoff,
        )
        result = expand_filing_context(
            initial, live, self.task.question, self.task.cutoff
        )
        repeated = expand_filing_context(
            initial, replay, self.task.question, self.task.cutoff
        )
        self.assertEqual(legacy, initial)
        self.assertNotEqual(result, legacy)
        self.assertEqual(result, repeated)
        self.assertLessEqual(wire_chars(result.values()), wire_chars(initial.values()))
        for p in result.values():
            self.assertTrue(any(p.text in v for v in p.page_views))
            self.assertNotIn("page_views", p.public())

    def test_reject_invalid_witnesses_before_recording(self):
        for bad in [
            replace(self.row, available="2021-01-01"),
            replace(self.row, text="uncited"),
            replace(self.row, url="https://issuer.example/report.pdf#page=5"),
            replace(self.row, page_views=("Sales rose to a conflicting value.",)),
            replace(self.row, kind="web"),
        ]:
            with self.subTest(bad=bad), self.assertRaises(CaseError):
                self.capture([self.row, bad])
            self.assertFalse(self.record.get("web_receipts"))
            self.assertFalse(any(Path(self.temp.name).glob("*.json")))

    def test_bad_indices_or_splicing_another_pages_excerpt_fails(self):
        public = self.row.public()
        for entries in [
            [{"indices": [True], "views": ["Sales rose"]}],
            [{"indices": [-1], "views": ["Sales rose"]}],
            [{"indices": [0, 0], "views": ["Sales rose"]}],
            [{"indices": [0, 1], "views": ["Sales rose"]}],
            [{"indices": [0], "views": ["other page"]}],
        ]:
            other = replace(
                self.row, url=self.row.edition + "#page=6", locator="p. 6"
            ).public()
            with self.subTest(entries=entries), self.assertRaises(CaseError):
                restore_passages(
                    {"passages": [public, other], "pdf_page_witnesses": entries},
                    self.task.cutoff,
                )
        with self.assertRaises(CaseError):
            restore_passages(
                {"passages": [{**public, "page_views": ["Sales rose"]}]},
                self.task.cutoff,
            )
