"""Development-only regression and fault tests. Never construct a live transport."""

import errno
import io
import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from evaluations.financegym_v2 import (
    batch,
    calculations,
    checkpoint,
    evidence,
    preparation_spend,
    web_session,
)
from evaluations.financegym_v2 import (
    research_policy as policy,
)
from evaluations.financegym_v2 import (
    workflow as w,
)
from evaluations.financegym_v2.dispatch_trace import Meter
from evaluations.financegym_v2.evaluator import (
    affordability,
    task_inventory,
)
from evaluations.financegym_v2.evaluator import (
    contract_demo as demo,
)
from evaluations.financegym_v2.evaluator import (
    reader_panel as panel,
)
from scripts import run_checkpoint, sol_provider
from scripts.disney_hulu_case import CaseError
from scripts.verified_arithmetic import Calculation
from tests import test_financegym_v2 as fixtures


class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.task, self.library = demo.case()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)

    def test_two_caps_identical_offline_replay_and_skip_tampering(self):
        for cap, expected in (("0.13", 4), ("0.25", 5)):
            with self.subTest(cap=cap):
                ticket = {
                    "case": "contract",
                    "arm": "adaptive",
                    "question": self.task.question,
                    "cutoff": self.task.cutoff,
                    "cap_usd": cap,
                    "registration": "offline-only",
                }
                dest = self.base / cap / "adaptive"
                dest.parent.mkdir()
                provider = fixtures.MeteredPilotTests().provider()
                cfg = checkpoint.configuration(ticket, self.library)
                meter = Meter(dest, batch.new_record(cfg, dest, Decimal(cap)), provider)
                report = w.research(
                    self.task, lambda q, c: self.library, meter, arm="adaptive"
                )
                self.assertEqual(report["state"], "complete")
                self.assertEqual(provider.generated, expected)
                self.assertLess(meter.spent, Decimal(cap))
                self.assertEqual(
                    checkpoint.replay(meter.record, self.library, report), report
                )
                self.assertEqual(provider.generated, expected)
                self.assertEqual(
                    set(report["history"][0]["coverage"]), {"R1", "R2", *w.FIELDS}
                )
                self.assertTrue(report["history"][0]["claim_changes"]["R1"]["added"])
                self.assertEqual(
                    bool(report["routing"].get("skipped_for_cost")), expected == 4
                )
                if expected == 4:
                    meter.record["skipped_calls"]["forecast.analyze"][
                        "protected_usd"
                    ] = "0"
                    with self.assertRaises(CaseError):
                        checkpoint.replay(meter.record, self.library, report)

    def test_tainted_passage_never_reaches_planner_writer_or_output(self):
        marker = "future-result-must-be-hidden"
        future = replace(
            self.library[0],
            available="2025-06-09",
            text=marker,
            title=marker,
            url="https://example.com/" + marker,
        )

        def ask(stage, prompt, limit, **kwargs):
            self.assertNotIn(marker, json.dumps(prompt))
            return demo.response(stage, prompt, limit)

        report = w.research(
            self.task, lambda q, c: [*self.library, future], ask, arm="adaptive"
        )
        self.assertNotIn(marker, json.dumps(report))
        self.assertEqual(report["state"], "complete")
        for item in [
            future,
            *(
                replace(self.library[0], url=u)
                for u in [
                    "https://@issuer.test/x",
                    "https://e.test:bad/",
                    "https://e.test/a b",
                    "http://issuer.test",
                ]
            ),
        ]:
            with self.assertRaises(CaseError):
                web_session.validate_passages([item], self.task.cutoff)

    def test_initial_and_followup_probes_drop_assumed_amounts(self):
        job = w.core.Search(
            query="Disney $8.61 billion outcome",
            titles=["Disney", "2025 review"],
            filing_terms="8.61 billion",
        )
        need = w.Need(
            anchor="what did Disney expect to pay",
            question="Was the amount USD 8.61 billion?",
            search=job,
        )
        needs = {"R1": need}
        policy.scoped(needs, self.task)
        self.assertNotIn("8.61", needs["R1"].model_dump_json())
        self.assertEqual(needs["R1"].search.titles, ["Disney"])
        self.assertFalse(
            policy.ungrounded(
                "tolerance ±2%", w.Task("Does it meet ±2%?", self.task.cutoff)
            )
        )
        self.assertTrue(
            policy.ungrounded("3%", w.Task("Is the actual rate 13%?", self.task.cutoff))
        )
        self.assertTrue(policy.ungrounded("June 2025 appraisal", self.task))
        revised = policy.followups(
            needs, {}, [], [], self.task.question + " acquisition"
        )
        self.assertLessEqual(len(revised), 3)
        self.assertEqual(
            policy.followups(
                needs, {}, list(revised), [], self.task.question + " acquisition"
            ),
            {},
        )

    def test_ungrounded_search_is_not_a_ranking_signal(self):
        review = w.Review(
            checks=[],
            missed_question_parts=[],
            unsupported_claims=[
                w.Unsupported(
                    item="R1",
                    witness="a witness",
                    reason="Missing. Search terms: New report 99%",
                )
            ],
        )
        task = self.task
        with patch.object(w, "select", return_value={}) as select:
            w.recover_evidence(
                review,
                {"R1": None},
                task,
                {},
                [],
                [],
                lambda jobs, c: [],
                adaptive=True,
            )
        self.assertNotIn("99%", str(select.call_args))

    def test_witnessed_objection_and_math_survive_a_cosmetic_rewrite(self):
        issue = w.Unsupported(
            item="R1", witness="unsupported detail", reason="Incorrect denominator"
        )
        review = w.Review(
            checks=[], missed_question_parts=[], unsupported_claims=[issue]
        )
        blocks = {
            "R1": [
                {
                    "text": "An unsupported detail",
                    "citations": ["q"],
                    "calculation_ids": [],
                }
            ],
            "R2": [
                {
                    "text": "Measured claim",
                    "citations": ["q"],
                    "calculation_ids": ["C1"],
                }
            ],
        }
        before = policy.protect_claims(review, blocks, {"R1": [], "R2": []})
        after = {"R1": [{**blocks["R1"][0], "text": "An   UNSUPPORTED detail"}]}
        errors = {}
        self.assertEqual(list(policy.retained(before, after, errors)), [issue])
        self.assertEqual(set(errors), {"unsupported", "preservation", "R1"})
        self.assertEqual(len(policy.delta(blocks, after)["R2"]["lost"]), 1)
        self.assertEqual(list(policy.retained(before, {"R2": blocks["R2"]}, {})), [])

    def test_issuer_possessive_and_insider_season_do_not_redirect_to_analysts(self):
        from evaluations.financegym_v2 import ownership

        registry = {
            "x": {"title": "Example Trust Inc", "ticker": "ET", "cik_str": 20},
            "y": {"title": "Analyst Corp", "ticker": "BC", "cik_str": 21},
        }
        for mark in ["'", "’"]:
            query = f"How do Example Trust{mark}s early 2024 insider sales compare with target cuts by analysts at BC?"
            self.assertEqual(
                ownership.issuers(registry, [], query), [("20", ["Example Trust"])]
            )
            self.assertEqual(
                list(map(str, ownership.window(query, "2024-07-01"))),
                ["2024-01-01", "2024-04-30"],
            )
        self.assertEqual(
            list(map(str, ownership.window("mid-2025 purchases", "2025-06-01"))),
            ["2025-05-01", "2025-06-01"],
        )

    def test_fiscal_age_and_ambiguous_period(self):
        task = w.Task("What were Disney's 2020 earnings?", self.task.cutoff)
        gateway = web_session.PublicGateway(
            task, self.base, self.base, http=lambda *a, **kw: self.fail("live")
        )
        job = w.core.Search(
            query="Disney earnings release", titles=["Disney"], filing_terms=""
        )
        self.assertEqual(gateway._quarterly_filing(job, task.cutoff), [])

    def test_book_value_is_a_comparator_and_excludes_future_edition(self):
        question = "What might liquidation leave common shareholders?"
        edition = "https://example.org/report.pdf"

        def page(n, text, date="2023-11-01"):
            return replace(
                self.library[0],
                kind="publisher_pdf",
                edition=edition,
                url=f"{edition}#page={n}",
                locator=f"p. {n}",
                text=text,
                available=date,
            )

        start = page(1, "Company operating overview for the period.")
        earlier = page(2, "Tangible book value per share at quarter end was $15.07.")
        later = page(3, "TBVPS $25.33.", "2024-01-01")
        result = evidence.find_primary(
            {"P1": start}, [start, later, earlier], question, self.task.cutoff
        )
        self.assertIn(earlier, result.values())
        self.assertNotIn(later, result.values())
        self.assertTrue(
            any("creditor" in item["check"] for item in policy.instructions(question))
        )

    def test_reader_bounded_references_link_exact_pages(self):
        url = "https://issuer.org/" + "x" * 250
        lines = [
            f"Statement {i} [P{i % 2 + 1}, p. {i % 2 + 1}](<{url}#page={i % 2 + 1}>)"
            for i in range(60)
        ]
        original = "\n".join(lines)
        short = policy.compact(original)
        self.assertTrue(policy.cited_report(short))
        self.assertFalse(policy.cited_report(original))
        self.assertEqual(short.count("Statement "), 60)
        self.assertIn("[source-P2]: <" + url + "#page=2>", short)
        self.assertFalse(
            policy.cited_report(short.replace("[source-P2]", "[source-P1]", 1))
        )
        self.assertFalse(policy.cited_report(short + "\n[source-P3]"))
        self.assertFalse(policy.cited_report("[P1](<https://user:pw@example.org>)"))
        with self.assertRaises(ValueError):
            policy.compact(original.replace("#page=1", "#page=4", 1))

    def test_duplicate_key_and_invalid_elapsed_fail_export(self):
        f = self.base / "answers.jsonl"
        original = self.task.public()
        row = {
            "question": self.task.question,
            "cutoff": self.task.cutoff,
            "report": "[P1](<https://x.test/>)",
            "num_docs_retrieved": 1,
            "elapsed_s": 1,
        }
        with patch.object(
            batch.runner,
            "tasks",
            return_value=[{**original, "task_id": "sample"}] * 400,
        ):
            for line in [
                '{"report":"forged",' + json.dumps(row)[1:],
                json.dumps({**row, "elapsed_s": 10**500}),
                "[]",
                json.dumps({**row, "elapsed_s": float("nan")}),
            ]:
                f.write_text((line + "\n") * 400)
                with self.assertRaises(CaseError):
                    batch.validate_file(None, f)

    def test_provider_failure_is_not_retried_or_echoed(self):
        for status in (401, 429, 503):
            exc = HTTPError(
                "https://example.test",
                status,
                "diagnostic",
                {},
                io.BytesIO(b'{"error":{"message":"do not echo"}}'),
            )
            with patch.object(sol_provider, "build_opener") as blocked:
                blocked.return_value.open.side_effect = exc
                with self.assertRaisesRegex(CaseError, str(status)) as caught:
                    sol_provider.OpenAIResponses("offline-only").generate({})
                blocked.return_value.open.assert_called_once()
                self.assertNotIn("do not echo", str(caught.exception))

    def test_killed_writer_disk_exhaustion_and_concurrent_lock(self):
        path = self.base / "sealed.json"
        with (
            run_checkpoint.own_run(self.base),
            self.assertRaisesRegex(CaseError, "Another process"),
            run_checkpoint.own_run(self.base),
        ):
            self.fail("second writer")
        program = """import os,sys
from pathlib import Path
from scripts.run_checkpoint import own_run,publish
p=Path(sys.argv[1])
with own_run(p.parent):
    publish(p,b'{"intact":true}')
    os._exit(57)
"""
        child = subprocess.run(
            [sys.executable, "-B", "-c", program, str(path)], check=False, timeout=30
        )
        self.assertEqual(child.returncode, 57)
        with run_checkpoint.own_run(self.base):
            with (
                patch.object(
                    run_checkpoint.os,
                    "fsync",
                    side_effect=OSError(errno.ENOSPC, "disk full"),
                ),
                self.assertRaises(OSError),
            ):
                run_checkpoint.publish(path, b"partial")
            self.assertEqual(run_checkpoint.load(path), {"intact": True})
            self.assertFalse(list(self.base.glob(".checkpoint-*")))

    def test_per_share_and_signed_units(self):
        def calc(a, b, op, unit):
            c = Calculation(
                metric="ratio", unit=unit, left="P1:30", right="P2:10", operator=op
            )
            return calculations.compile_plan(
                [c], {"P1": {"text": a}, "P2": {"text": b}}, self.task.rule
            )

        self.assertEqual(
            calc("USD 30 million", "10 million shares", "divide", "USD/share")[0]["C1"][
                "value"
            ],
            "3",
        )
        for claim in [
            ("USD 30 million", "10 million shares", "divide", "EUR/share"),
            ("USD 30 per share", "USD 10 million", "add", "USD million"),
            ("USD 30 million", "USD 10 million", "multiply", "USD million"),
            ("USD 30 million", "EUR 10 million", "subtract", "USD million"),
        ]:
            self.assertIn("C1", calc(*claim)[1])
        self.assertFalse(
            calc("30%", "10 bps", "spread_basis_points", "basis points")[1]
        )
        self.assertEqual(
            Decimal(
                calc("30%", "10 bps", "spread_basis_points", "basis points")[0]["C1"][
                    "value"
                ]
            ),
            2990,
        )

    def test_tamper_paid_authority_and_receipts(self):
        self.assertEqual(
            preparation_spend.contract()["settled_estimate_usd"], "0.0045057"
        )
        for name in preparation_spend.PINS:
            src = preparation_spend.BASE / f"development-{name}.json"
            (self.base / src.name).write_bytes(src.read_bytes())
        for path in self.base.glob("*.json"):
            data = path.read_bytes()
            path.write_bytes(data + b"\n")
            with self.assertRaises(ValueError):
                preparation_spend.contract(self.base)
            path.write_bytes(data)

    def test_scoring_public_arithmetic_with_unequal_criteria_and_failed_rows(self):
        a = panel.question({"pre": [[4, 4, 4], [2, 3, 1]], "post": [[0, 0, 0]]})
        self.assertEqual(a, {"pre": 0.75, "post": 0.0, "overall": 0.5})
        self.assertEqual(panel.uncertainty([0.5, 0])["mean"], 0.25)
        self.assertEqual(
            panel.paired({"a": 0.5, "b": 0}, {"a": 0, "b": 0})["interval"], [0, 0.5]
        )
        for grades in ([[3, 4], [0]], [[True]], [[5]]):
            with self.assertRaises(ValueError):
                panel.rubric_mean(grades)
        with self.assertRaises(ValueError):
            panel.paired({"a": 0}, {"b": 0})

    def test_masked_grades_require_verbatim_credit_and_count_every_slot(self):
        q = [{"case": "event", "question": "What changed?", "cutoff": "2024-04-01"}]
        rubric = {
            "event": {
                "available": "2024-03-30",
                "source": "https://example.org/",
                "pre": ["state change"],
                "outcome": "must remain hidden",
            }
        }
        rows, key = panel.packet(
            q,
            rubric,
            {
                ("event", "single"): ("complete", "Real quotation"),
                ("event", "team"): ("withheld", "Hidden report"),
            },
            ["single", "team"],
            salt="private",
        )
        self.assertNotIn("hidden", str(rows).lower())
        self.assertNotIn("single", str(rows))
        forms = panel.blank(rows)
        with self.assertRaises(ValueError):
            panel.score(rows, [forms])
        for group in next(iter(forms.values())).values():
            for item in group:
                item.update(
                    mark=3,
                    quote="Fake quotation",
                    reason="grade",
                    source_check="checked",
                )
        with self.assertRaises(ValueError):
            panel.score(rows, [forms])
        for group in next(iter(forms.values())).values():
            for item in group:
                item["quote"] = "Real quotation"
        result = panel.score(rows, [forms])
        self.assertEqual(
            {arm: result[alias]["overall"] for alias, (_, arm) in key.items()},
            {"single": 0.75, "team": 0},
        )
        rubric["event"]["available"] = "2024-04-02"
        with self.assertRaises(ValueError):
            panel.packet(
                q, rubric, {("event", "s"): ("failed", "")}, ["s"], salt="test"
            )

    def test_diagnostic_notes_are_not_planning_inputs(self):
        rows = [
            json.loads(line)
            for line in (preparation_spend.BASE / "questions.jsonl")
            .read_bytes()
            .splitlines()
        ]
        self.assertEqual(len({r["task_id"] for r in rows}), 400)
        self.assertEqual(task_inventory.summary(rows)["total_analytical_parts"], 1183)
        for row in rows:
            task = w.Task(row["question"], row["cutoff"])
            self.assertEqual(
                json.loads(w.first_request(task, "adaptive")["input"]), task.public()
            )

    def test_pool_preserves_unstarted_floor_on_stress(self):
        rows = [{"peak_required_usd": "0.32", "settled_usd": "0.27"}] * 400
        self.assertLess(
            affordability.replay(
                rows, Decimal(82), case_cap=Decimal(".32"), floor=Decimal(".18")
            ),
            400,
        )
        self.assertEqual(affordability.replay(rows, Decimal(82)), 0)


class FilingReceiptTests(unittest.TestCase):
    def test_tender_documents_are_bound_to_the_edgar_filing_and_day(self):
        from evaluations.financegym_v2 import tenders

        question = "How does Example's cash offer change the negotiation?"
        cutoff = "2024-03-12"
        row = [
            "345",
            "0000000345-24-000055",
            "SC TO-T",
            "2024-03-12",
            "2024-03-12T10:15:00Z",
            "offer.htm",
        ]
        raw = b"<DOCUMENT>\n<TYPE>SC TO-T\n<SEQUENCE>1\n<FILENAME>offer.htm\n<TEXT><html><body><p>SECURITIES AND EXCHANGE COMMISSION</p><p>Example filed this tender offer for public comment and negotiation.</p><script>ghost</script></body></html></TEXT></DOCUMENT>"

        def directory(entry):
            return json.dumps(
                {
                    "cik": "345",
                    "filings": {
                        "recent": {
                            k: [v]
                            for k, v in zip(tenders.FIELDS, entry[1:], strict=True)
                        }
                    },
                }
            ).encode()

        for i, bad in [
            (4, "2024-03-12T23:00:00-04:00"),
            (5, "../secret.htm"),
            (2, "10-Q"),
            (3, "2024-03-13"),
        ]:
            changed = row.copy()
            changed[i] = bad
            self.assertEqual(tenders.latest(directory(changed), row[0], cutoff), [])
        for bad in (raw[:-12], raw.replace(b"offer.htm", b"other.htm")):
            with self.assertRaises(ValueError):
                tenders.excerpts(bad, row, cutoff, question)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)

            def index(*a, **kw):
                return directory(row)

            def html(*a, **kw):
                return raw

            result, status = tenders.search("345", question, cutoff, index, html, path)
            self.assertTrue(result)
            self.assertNotIn("ghost", str(result))
            tenders.verify(result, [status], cutoff, path, question)
            with self.assertRaises(CaseError):
                tenders.verify(
                    [replace(result[0], text="changed")],
                    [status],
                    cutoff,
                    path,
                    question,
                )
            next(path.glob("*.htm")).write_bytes(b"changed")
            with self.assertRaises(CaseError):
                tenders.verify(result, [status], cutoff, path, question)

    def test_financing_exhibits_must_belong_to_verified_tender(self):
        from evaluations.financegym_v2 import tenders

        question = "How does Example's financing affect its cash offer?"
        row = [
            "345",
            "0000000345-24-000055",
            "SC TO-T",
            "2024-03-12",
            "2024-03-12T10:15:00Z",
            "offer.htm",
        ]
        html = b"""<DOCUMENT>
<TYPE>SC TO-T
<SEQUENCE>1
<FILENAME>offer.htm
<TEXT><html><body><p>SECURITIES AND EXCHANGE COMMISSION</p><p>Example proposed this cash offer to its shareholders.</p>
<table><tr><td><a href="../escape.htm">(b)(1)</a><a href="https://foreign.invalid/redirect.htm">(b)(1)</a>
<a href="funds.htm">(b)(1)*</a></td></tr></table></body></html></TEXT></DOCUMENT>"""
        child = b"""<DOCUMENT>
<TYPE>EX-99.(B)(1)
<SEQUENCE>9
<FILENAME>funds.htm
<TEXT><html><body><p>Example Financing Commitment Letter</p><p>The agreement is subject solely to the conditions set forth below.</p></body></html></TEXT></DOCUMENT>"""
        self.assertEqual(tenders.exhibits(html, row, question), [("funds.htm", "1")])
        self.assertEqual(tenders.exhibits(html, row, "What is the cash offer?"), [])
        with self.assertRaises(ValueError):
            tenders.funding_excerpts(child, row, row[3], ("funds.htm", "2"))
        with self.assertRaises(ValueError):
            tenders.funding_excerpts(child, row, "2024-03-11", ("funds.htm", "1"))
        urls = []

        def fetch(url, **kwargs):
            urls.append(url)
            return child if url.endswith("/funds.htm") else html

        def index(*a, **kwargs):
            return json.dumps(
                {
                    "cik": row[0],
                    "filings": {
                        "recent": {
                            k: [v] for k, v in zip(tenders.FIELDS, row[1:], strict=True)
                        }
                    },
                }
            ).encode()

        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            items, status = tenders.search(row[0], question, row[3], index, fetch, path)
            self.assertEqual(
                urls,
                [
                    tenders.identity(row, row[3])[0],
                    tenders.identity(row, row[3])[0].replace("offer.htm", "funds.htm"),
                ],
            )
            self.assertTrue(
                any(
                    "subject solely" in p.text
                    for p in evidence.select(items, [question], row[3]).values()
                )
            )
            tenders.verify(items, [status], row[3], path, question)
            changed = json.loads(json.dumps(status))
            changed["exhibits"][0][1] = "other.htm"
            with self.assertRaises(CaseError):
                tenders.verify(items, [changed], row[3], path, question)
            (path / ("tender-" + evidence.digest(child) + ".htm")).write_bytes(
                child + b" "
            )
            with self.assertRaises(CaseError):
                tenders.verify(items, [status], row[3], path, question)

    def test_future_calendar_milestone_within_premise_triggers_analysis(self):
        def triggers(q):
            return policy.strategy(q, {}, {}, {}, cutoff="2024-03-11")[
                "forecast_triggers"
            ]

        self.assertIn(
            "later calendar year", triggers("How does the 2025 target affect funding?")
        )
        self.assertEqual(triggers("How did the 2023 target affect funding?"), [])

    def test_partially_answered_witness_is_retained_with_its_source(self):
        verdict = w.Verdict(
            item="R1",
            grade="partial",
            witness="Existing evidence",
            reason="Add a comparison",
        )
        review = w.Review(
            checks=[verdict], unsupported_claims=[], missed_question_parts=[]
        )
        claim = {
            "text": "Existing evidence supports this.",
            "pids": ["P2"],
            "calculation_ids": [],
        }
        blocks = {"R1": [claim]}
        keep = policy.protect_claims(
            review, blocks, {"R1": ["incomplete"]}, retain_anchors=True
        )
        for modified in [
            dict(claim, text="New unrelated sentence."),
            dict(claim, pids=["P8"]),
        ]:
            errors = {}
            list(policy.retained(keep, {"R1": [modified]}, errors))
            self.assertIn("preservation", errors)
        errors = {}
        list(policy.retained(keep, blocks, errors))
        self.assertEqual(errors, {})

    def test_crash_right_after_writer_skip_reconstructs_a_terminal_refusal(self):
        task, library = demo.case()
        ticket = {
            "case": "contract",
            "arm": "adaptive",
            "question": task.question,
            "cutoff": task.cutoff,
            "cap_usd": "0.05",
            "registration": "offline-only",
        }
        provider = fixtures.MeteredPilotTests().provider()
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "adaptive"
            record = batch.new_record(
                checkpoint.configuration(ticket, library), folder, Decimal(".05")
            )
            meter = Meter(folder, record, provider)
            with self.assertRaises(sol_provider.BudgetExhausted):
                w.research(task, lambda q, c: library, meter, arm="adaptive")
            self.assertEqual(
                checkpoint.replay(meter.record, library, None)["state"], "failed"
            )
            self.assertEqual(provider.generated, 2)
