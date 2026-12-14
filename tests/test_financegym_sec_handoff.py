"""Rehearsal evidence and financial readiness are different checks."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evaluations.financegym_v2 import ownership, tenders
from evaluations.financegym_v2.evaluator import checks, sec_handoff
from evaluations.financegym_v2.evidence import ROOT, digest
from evaluations.financegym_v2.workflow import Task
from scripts.disney_hulu_case import CaseError
from tests.test_financegym_v2_ownership import (
    CIK,
    CUTOFF,
    ORIGINAL,
    QUESTION,
    TICKET,
    directory,
    row,
)


class RehearsalControls(unittest.TestCase):
    def test_tender_followup_is_bounded_to_the_same_publisher_and_one_hop(self):
        question = "Did Example obtain antitrust clearance for its cash offer?"
        stamps = ["2024-04-03", "2024-03-06"] + ["2024-03-07"] * 6
        rows = [
            [
                f"0000000345-24-{n:06d}",
                "DFAN14A",
                filed,
                filed + "T12:00:00Z",
                f"doc{n}.htm",
            ]
            for n, filed in enumerate(stamps)
        ]
        recent = {k: list(v) for k, v in zip(tenders.FIELDS, zip(*rows), strict=True)}
        metadata = json.dumps({"cik": "345", "filings": {"recent": recent}})
        downloads = []

        def download(url, *, max_bytes):
            self.assertTrue(url.startswith(ownership.ARCHIVES + "345/"))
            name = url.rsplit("/", 1)[1]
            downloads.append(name)
            date = "3/7/2024" if name == "doc0.htm" else "3/6/2024"
            return (
                f"<DOCUMENT>\n<TYPE>DFAN14A\n<SEQUENCE>1\n<FILENAME>{name}\n"
                "<TEXT><html><body><p>SECURITIES AND EXCHANGE COMMISSION</p>"
                f"<p>Example cash offer. {date} Antitrust clearance reported.</p>"
                '<a href="https://example.invalid/other">Read more</a>'
                "</body></html></TEXT></DOCUMENT>"
            ).encode()

        cutoff = stamps[0]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            items, info = tenders.search(
                "345",
                question,
                cutoff,
                lambda *a, **kw: metadata.encode(),
                download,
                root,
            )
            self.assertEqual(len(downloads), len(tenders.FORMS))
            self.assertEqual(len(set(downloads)), len(downloads))
            self.assertNotIn("doc1.htm", downloads)
            self.assertEqual(len(items), 5)
            self.assertEqual(info["extraction"], 2)
            tenders.verify(items, [info], cutoff, root, question)
            legacy = dict(info)
            del legacy["extraction"]
            tenders.verify(items, [legacy], cutoff, root, question)
            with self.assertRaises(CaseError):
                tenders.verify(
                    items, [dict(info, extraction=3)], cutoff, root, question
                )
            with self.assertRaises(CaseError):
                tenders.verify(items[:-1], [info], cutoff, root, question)
            downloads.clear()
            short = {k: v[:3] for k, v in recent.items()}
            metadata = json.dumps({"cik": "345", "filings": {"recent": short}})
            tenders.search(
                "345",
                question,
                cutoff,
                lambda *a, **kw: metadata.encode(),
                download,
                root,
            )
            self.assertEqual(downloads, ["doc0.htm", "doc2.htm"])

    def test_a_dated_regulatory_lead_only_opens_eligible_same_issuer_notices(self):
        def notice(n, filed, accepted=None, form="DFAN14A"):
            return [
                "345",
                f"0000000345-24-{n:06d}",
                form,
                filed,
                (accepted or filed) + "T12:00:00Z",
                f"doc{n}.htm",
            ]

        recent = notice(9, "2024-04-03")
        earlier = notice(3, "2024-03-07")
        rows = [
            recent,
            notice(6, "2024-03-07", "2024-04-05"),
            notice(5, "2024-03-09"),
            notice(4, "2024-03-07", form="SC TO-T/A"),
            earlier,
            notice(1, "2023-05-01"),
        ]
        index = {
            "cik": "345",
            "filings": {
                "recent": {
                    k: [v[i] for v in rows]
                    for i, k in enumerate(tenders.FIELDS, start=1)
                }
            },
        }
        question = "What does antitrust clearance imply for the cash offer?"
        lead = "3/9/2024 Price update 3/7/2024 Agencies grant antitrust clearance."

        def next_rows(text, query=question):
            return tenders.follow_notices(
                json.dumps(index), "345", "2024-04-04", query, text, recent
            )

        self.assertEqual(next_rows(lead), [earlier])
        self.assertEqual(next_rows(lead, "Is the price sufficient?"), [])
        self.assertEqual(next_rows("3/9/2024 Visits. 4/40/2024 HSR clearance"), [])
        self.assertEqual(next_rows("5/1/2023 Antitrust clearance."), [])
        self.assertEqual(next_rows("4/3/2024 Antitrust clearance."), [])
        self.assertEqual(next_rows("4/8/2024 Antitrust clearance."), [])
        self.assertEqual(
            next_rows("3/7/2024 Price update. 3/8/2024 Antitrust news"), []
        )
        index["cik"] = "456"
        with self.assertRaisesRegex(ValueError, "Wrong SEC"):
            next_rows(lead)

    def test_distinct_proposal_terms_can_replace_a_disclaimer_without_raising_the_limit(
        self,
    ):
        filed = "The tender offer is for $40.20 per share in cash."
        proposal = (
            "The parties discussed $41.50 per share after rejecting the first proposal. "
            "There is no assurance either party will agree."
        )
        advisory = (
            "This communication contains forward-looking statements and risks. " * 3
        )
        original = [filed, "Timing", "Funding", "Antitrust", advisory]
        fee = "The revised fee per share in this proxy contest was $10."
        extra = "Directors received $12 a share for their own holdings."
        blocks = [*original, fee, extra, proposal]
        chosen = tenders.retain_proposal(blocks, original)
        self.assertEqual(chosen, original[:4] + [proposal])
        self.assertEqual(tenders.retain_proposal(blocks[:-1], original), original)
        self.assertEqual(tenders.retain_proposal(blocks, chosen), chosen)
        self.assertEqual(tenders.retain_proposal(blocks, original[:4]), original[:4])
        for other in (
            "The parties discussed $40.20 a share.",
            "The parties proposed $20/share." + " Additional conditions." * 20,
        ):
            self.assertEqual(tenders.retain_proposal([other], original), original)
        self.assertEqual(original[-1], advisory)
        with_terms = original[:4] + [advisory + " " + filed]
        self.assertEqual(tenders.retain_proposal(blocks, with_terms), with_terms)

    def test_offline_success_does_not_clear_a_funded_run(self):
        original = json.loads(
            (ROOT / "research/repair21/offline-current.json").read_bytes()
        )
        result = checks.acceptance(original)
        self.assertFalse(result["authorizes_spending"])
        self.assertFalse(result["confirmed_benchmark_win"])
        self.assertEqual(result["quality_score"], "unmeasured")
        self.assertEqual(result["engineering_checks"], "passed")
        original["model_api_calls"] = 1
        with self.assertRaises(ValueError):
            checks.acceptance(original)

    def test_offline_receipts_must_reach_the_writer_and_survive_reopening(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("socket.getaddrinfo", side_effect=AssertionError("Outbound request")),
        ):
            cache = Path(tmp)
            task = Task(QUESTION, CUTOFF)
            trace, proof = sec_handoff.recover(task, cache)
            self.assertEqual(trace["writer_passages"], 0)
            self.assertFalse(proof["transport_reads"])
            registry = {
                "0": {
                    "cik_str": int(CIK),
                    "ticker": "JPM",
                    "title": "JPMorgan Chase & Co.",
                }
            }
            submission = {"cik": CIK, "filings": {"recent": directory(row())}}
            for url, raw in (
                (ownership.REGISTRY, json.dumps(registry).encode()),
                (
                    ownership.SUBMISSIONS + "CIK0000019617.json",
                    json.dumps(submission).encode(),
                ),
                (TICKET.url(CIK, raw=True), ORIGINAL.read_bytes()),
            ):
                (cache / digest(url.encode())).write_bytes(raw)
            trace, proof = sec_handoff.recover(task, cache)
            self.assertEqual(trace["writer_passages"], 1)
            self.assertEqual(proof["transport_reads"], 3)
            self.assertTrue(proof["replay_identical"])
            self.assertEqual(trace["source_kinds"], ["sec_ownership"])
            self.assertEqual((trace, proof), sec_handoff.recover(task, cache))
            earlier, _ = sec_handoff.recover(Task(QUESTION, "2024-02-21"), cache)
            self.assertEqual(earlier["writer_passages"], 0)
