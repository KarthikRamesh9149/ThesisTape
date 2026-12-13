"""Unpaid contract, integrity, point-in-time and funding tests for the new candidate."""

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError
from urllib.response import addinfourl
from zipfile import ZipFile

from evaluations.financegym_v2 import evidence, gateway, pilot
from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evaluator import checks
from evaluations.financegym_v2.evaluator import contract_demo as demo
from scripts import research_desk_agent as core
from scripts.sol_provider import Result


def ref(pid, quote):
    return core.Ref(passage=pid, quote=quote)


def run_demo(modify=None, *, arm="team", repair=True):
    task, library = demo.case()
    calls = []

    def ask(stage, prompt, limit):
        calls.append(stage)
        original = demo.response(stage, prompt, limit)
        return modify(stage, prompt, original) if modify else original

    result = w.research(
        task, lambda searches, cutoff: library, ask, arm=arm, allow_repair=repair
    )
    return result, calls


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.task, self.p = demo.case()
        self.one = self.p[0]

    def test_cutoff_before_any_title_or_url_is_exposed(self):
        future = replace(
            self.one,
            title="SECRET TITLE",
            available="2025-06-09",
            text="SECRET FUTURE OUTCOME " + self.one.text,
            url="https://example.com/secret-url",
        )
        q = [self.task.question]
        a = evidence.select(self.p, q, self.task.cutoff)
        b = evidence.select([future, *reversed(self.p), self.p[0]], q, self.task.cutoff)
        self.assertEqual(a, b)
        self.assertNotIn("SECRET", str([p.public() for p in b.values()]))

    def test_stable_bounded_context(self):
        rows = [
            replace(self.one, text=f"Company revenue guidance change for quarter {i}.")
            for i in range(60)
        ]
        a = evidence.select(
            rows, ["quarter guidance"], self.task.cutoff, limit=9, chars=230
        )
        self.assertTrue(a)
        self.assertLessEqual(sum(len(p.text) for p in a.values()), 230)
        self.assertEqual(
            a,
            evidence.select(
                reversed(rows),
                ["quarter guidance"],
                self.task.cutoff,
                limit=9,
                chars=230,
            ),
        )
        self.assertFalse(evidence.select(rows, ["aardvark"], self.task.cutoff))

    def test_page_open_is_scoped(self):
        p = replace(
            self.one,
            kind="publisher_pdf",
            locator="p. 1",
            text="Quarterly margin and cash results.",
        )
        p2 = replace(p, text="Costs and revised cash guidance fell in the quarter.")
        other = replace(p2, edition="https://elsewhere.example/data")
        after = replace(p2, available="2024-01-01")
        opened = evidence.open_pages(
            {"P1": p},
            [p, p2, other, after],
            [w.OpenPage(passage="P1", find="cash guidance")],
            self.task.cutoff,
        )
        self.assertEqual(list(opened.values()), [p2])
        with self.assertRaises(ValueError):
            evidence.open_pages(
                {}, [], [w.OpenPage(passage="P7", find="cash")], self.task.cutoff
            )

    def test_publisher_dates_domains_and_redirect_shape(self):
        url = "https://www150.statcan.gc.ca/n1/daily-quotidien/250523/dq250523a-eng.htm"
        self.assertTrue(
            gateway.direct_edition(url, "2025-05-23")["url"].endswith(".pdf")
        )
        for u in [
            url.replace("gc.ca", "gc.ca.example"),
            url + "?today=1",
            url + "#new",
            url.replace("https:", "http:"),
            url.replace("dq250523", "dq250525"),
        ]:
            self.assertIsNone(gateway.direct_edition(u, "2025-06-01"))
        self.assertIsNone(gateway.direct_edition(url, "2025-05-22"))

    def test_corrupted_source_rejected_prior_to_extraction(self):
        with self.assertRaisesRegex(ValueError, "bytes"):
            evidence.pdf_passages(evidence.editions()[0], b"changed")

    def test_only_eligible_files_are_opened(self):
        with patch.object(
            evidence,
            "editions",
            return_value=[{"available": "2025-06-09", "title": "hidden"}],
        ):
            self.assertEqual(
                evidence.local_passages("2023-01-01", Path("/does-not-exist")), []
            )

    def test_wrong_search_cutoff_rejected(self):
        with self.assertRaisesRegex(ValueError, "cutoff"):
            evidence.archived_passages(
                {"request": {"max_date": "2026-02-04"}, "sources": []}, "2026-02-03"
            )


class ClaimTests(unittest.TestCase):
    def setUp(self):
        self.task = w.Task(
            "Given 0.9% in March 2025, how would softer retail affect growth?",
            "2025-06-17",
        )
        self.passages = {
            "P1": {
                "url": "https://issuer.example/a",
                "text": "Retail volumes rose 0.9% in March 2025. Sales fell 2.4% in April 2025.",
            }
        }
        self.refs = [ref("P1", "Retail volumes rose 0.9% in March 2025.")]

    def check(self, text, mode="fact", refs=None):
        c = w.Claim(mode=mode, text=text, citations=refs or self.refs)
        return w.compile_claim(c, self.task, self.passages, {})["text"]

    def test_corroborated_question_value_does_not_lose_answer(self):
        self.assertEqual(
            self.check("Retail volumes rose {{Q|0.9%}} in March."),
            "Retail volumes rose 0.9% in March.",
        )

    def test_calendar_and_cutoff(self):
        self.assertIn(
            "March 2025", self.check("Assess {{Q|March 2025}} as of {{DATE}}.")
        )
        with self.assertRaises(ValueError):
            self.check("Assess {{Q|May 2025}} in the current period.")

    def test_numerical_mutations(self):
        for text in [
            "Growth was {{P1|9%}} in March.",
            "Growth was -{{P1|0.9%}} in March.",
            "Growth was {{P1|0.9}} percentage points in March.",
            "Sales slipped {{P1|2.4%}} in April.",
            "Growth was 9 percent in March.",
            "USD {{P1|0.9}} billion was paid.",
        ]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.check(text)

    def test_question_only_number_requires_a_local_condition(self):
        self.task = w.Task(
            "If the proposed purchase price is $10 million, what could affect service costs?",
            "2025-06-17",
        )
        with self.assertRaises(ValueError):
            self.check("The purchase price is {{Q|$10 million}}.")
        self.assertIn(
            "$10 million",
            self.check(
                "If the price is {{Q|$10 million}}, service costs could rise.",
                "conditional",
            ),
        )

    def test_currency_words_scale_and_figure_must_agree_at_one_occurrence(self):
        source = "Operating profit was 121.5 billion yen. The fee was 5 million Canadian dollars; revenue was 25 billion US dollars."
        self.passages["P1"]["text"] = source
        cites = [ref("P1", source)]
        for changed in (
            "Operating profit was {{P1|121.5}} billion dollars.",
            "The fee was {{P1|5}} billion Canadian dollars.",
            "The fee was {{P1|5}} million US dollars.",
        ):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                self.check(changed, refs=cites)
        for correct in (
            "Operating profit was JPY {{P1|121.5}} billion.",
            "The fee was CAD {{P1|5}} million.",
            "Revenue was {{P1|25}} billion US dollars.",
        ):
            self.assertIn("was", self.check(correct, refs=cites))

    def test_false_locator_and_swapped_quote_fail(self):
        for refs in [
            [ref("P2", "Retail volumes rose")],
            [ref("P1", "Retail volumes fell")],
        ]:
            with self.assertRaises(ValueError):
                self.check("Volumes were stronger in March.", refs=refs)

    def test_known_case_includes_checked_arithmetic(self):
        from scripts.verified_arithmetic import Calculation, compile_plan

        op = Calculation(
            metric="difference",
            unit="percentage points",
            operator="subtract",
            left="P1:2.4",
            right="P1:0.9",
        )
        math, errors = compile_plan([op], self.passages, None)
        self.assertFalse(errors)
        task, registry = demo.case()
        entry = replace(registry[0], text=self.passages["P1"]["text"])
        claim = w.Claim(
            mode="interpretation",
            text="The magnitude gap is {{C1}} percentage points.",
            citations=[ref("P1", entry.text)],
        )
        draft = w.Draft(answers=[w.Answer(need="R1", claims=[claim])], outlook=None)
        memo, _, _ = w.assemble(task, {"R1": object()}, draft, {"P1": entry}, math)
        self.assertIn("1.5", memo)
        self.assertIn("Checked calculations", memo)
        self.assertIn("2.4", memo)
        for text in (
            "The magnitude gap is {{C1}} billion yen.",
            "The magnitude gap is − {{C1}} percentage points.",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                w.compile_claim(
                    claim.model_copy(update={"text": text}), task, self.passages, math
                )


class WorkflowTests(unittest.TestCase):
    def test_full_case_replays_and_control_uses_same_writer(self):
        team, stages = run_demo()
        control, other = run_demo(arm="single")
        self.assertEqual(w.release(team), w.release(control))
        self.assertIn("forecast.analyze", stages)
        self.assertNotIn("forecast.analyze", other)
        self.assertIn("$8.61 billion", w.release(team))
        self.assertIn("final price was still unknown", w.release(team))

    def test_post_review_mutation_blocks_release(self):
        result, _ = run_demo()
        for key in ["memo", "evidence", "needs"]:
            with self.subTest(key=key):
                changed = copy.deepcopy(result)
                if key == "memo":
                    changed[key] = changed[key].replace(
                        "initial payment", "final price"
                    )
                else:
                    changed[key].clear()
                with self.assertRaises(ValueError):
                    w.release(changed)

    def test_missing_core_answer_and_watchlist_withheld(self):
        def mutate(stage, prompt, raw):
            obj = json.loads(raw)
            if stage == "lead.memo":
                obj["answers"] = obj["answers"][:1]
                obj["outlook"] = None
            return json.dumps(obj)

        result, _ = run_demo(mutate, repair=False)
        self.assertEqual("withheld", result["state"])
        self.assertIn("R2", result["reasons"])
        self.assertIn("base_case", result["reasons"])
        with self.assertRaises(ValueError):
            w.release(result)

    def test_review_witness_must_belong_to_same_item(self):
        def mutate(stage, prompt, raw):
            obj = json.loads(raw)
            if stage == "review.initial":
                obj["checks"][0]["witness"] = obj["checks"][1]["witness"]
            return json.dumps(obj)

        result, _ = run_demo(mutate, repair=False)
        self.assertEqual("withheld", result["state"])

    def test_independent_review_blocks_contradicted_financial_prose(self):
        def mutate(stage, prompt, raw):
            obj = json.loads(raw)
            if stage == "lead.memo":
                obj["answers"][0]["claims"][0]["text"] = obj["answers"][0]["claims"][0][
                    "text"
                ].replace("initial payment", "final price")
            if stage == "review.initial":
                obj["unsupported_claims"] = [
                    {
                        "item": "R1",
                        "witness": "final price",
                        "reason": "Calling the initial amount the final price contradicts the filing.",
                    }
                ]
            return json.dumps(obj)

        result, _ = run_demo(mutate, repair=False)
        self.assertIn("unsupported", result["reasons"])

    def test_repair_keeps_already_valid_claims(self):
        def mutate(stage, prompt, raw):
            obj = json.loads(raw)
            if stage == "review.initial":
                obj["checks"][1]["grade"] = "partial"
            if stage == "lead.revise":
                obj["answers"][0]["claims"][0]["text"] = (
                    "This unrelated replacement should never reach the reader."
                )
            return json.dumps(obj)

        r, stages = run_demo(mutate)
        self.assertEqual(stages.count("lead.revise"), 1)
        self.assertNotIn("unrelated replacement", w.release(r))
        self.assertIn("$8.61 billion", w.release(r))
        self.assertEqual(len(r["history"]), 2)

    def test_no_evidence_stops_before_writer(self):
        t, _ = demo.case()
        calls = []

        def ask(s, p, l):
            calls.append(s)
            return demo.response(s, p, l)

        r = w.research(t, lambda jobs, cutoff: [], ask)
        self.assertEqual(r["state"], "withheld")
        self.assertEqual(calls, ["orchestrator.plan"])

    def test_invalid_json_gets_one_bounded_format_repair(self):
        task, lib = demo.case()
        calls = []

        def ask(stage, prompt, limit):
            calls.append(stage)
            if stage == "research.evidence":
                return "{"
            return demo.response(stage.removesuffix(".format"), prompt, limit)

        self.assertEqual(
            w.research(task, lambda jobs, c: lib, ask)["state"], "complete"
        )
        self.assertEqual(calls.count("research.evidence.format"), 1)

    def test_transport_error_cannot_trigger_format_retry(self):
        task, _ = demo.case()
        calls = []

        def lost(stage, prompt, limit):
            calls.append(stage)
            raise TimeoutError("unknown dispatch")

        with self.assertRaises(TimeoutError):
            w.research(task, lambda j, c: [], lost)
        self.assertEqual(calls, ["orchestrator.plan"])

    def test_reviewer_cannot_drop_an_unanswered_clause_on_recheck(self):
        task, library = demo.case()
        for repair in ("no matching clause", "same answer", "substantive correction"):
            with self.subTest(repair=repair):
                stages = []

                def ask(stage, prompt, limit, repair=repair, stages=stages):
                    stages.append(stage)
                    if stage == "research.arithmetic_repair":
                        return json.dumps({"operations": []})
                    if stage == "orchestrator.additions":
                        plan = json.loads(
                            demo.response("orchestrator.plan", prompt, limit)
                        )
                        plan["needs"] = [
                            plan["needs"][0 if repair == "no matching clause" else 1]
                        ]
                        plan["requires_calculation"] = True
                        return json.dumps(plan)
                    obj = json.loads(demo.response(stage, prompt, limit))
                    if stage == "review.initial":
                        obj["missed_question_parts"] = [demo.ANCHORS[1]]
                    if stage == "lead.revise" and repair == "substantive correction":
                        obj["answers"][1]["claims"][1]["text"] += (
                            " The size of the additional cash payment depended on that appraisal."
                        )
                    return json.dumps(obj)

                result = w.research(task, lambda jobs, cutoff: library, ask)
                self.assertEqual(
                    stages.count("research.arithmetic_repair"),
                    int(repair != "no matching clause"),
                )
                if repair == "substantive correction":
                    self.assertIn("depended on that appraisal", w.release(result))
                else:
                    self.assertEqual(result["state"], "withheld")
                    self.assertIn(demo.ANCHORS[1], result["reasons"]["omitted"])


class PilotTests(unittest.TestCase):
    def test_open_web_registration_funding_and_weak_grade(self):
        fixed, web = pilot.prepare(), pilot.prepare("public-web")
        self.assertEqual(web["maximum_first_pilot_usd"], "2.00")
        self.assertNotEqual(
            fixed["assignments"][0]["registration"],
            web["assignments"][0]["registration"],
        )
        self.assertEqual(
            [r["first_request_sha256"] for r in fixed["assignments"]],
            [r["first_request_sha256"] for r in web["assignments"]],
        )
        with (
            tempfile.TemporaryDirectory() as td,
            self.assertRaisesRegex(ValueError, "funding"),
        ):
            pilot.launch(
                Decimal(140),
                Decimal(4),
                Decimal(2),
                web["assignments"][0]["registration"],
                lambda: self.fail("provider opened"),
                directory=Path(td),
                source_mode="public-web",
                accounting=lambda: {
                    "settled_estimate_usd": "138.9301349",
                    "outstanding_usd": "0.008229375",
                },
            )
        from evaluations.financegym_v2.evaluator.benchmark_audit import gate_example

        self.assertFalse(gate_example()["enough_for_broader_trial"])

    def test_paired_tickets_and_inputs(self):
        tasks = pilot.schedule()
        self.assertEqual(tasks, pilot.schedule())
        self.assertEqual(sum(Decimal(r["cap_usd"]) for r in tasks), Decimal("2.00"))
        for r in tasks:
            p = w.first_request(w.Task(r["question"], r["cutoff"]), r["arm"])
            self.assertEqual(
                set(json.loads(p["input"])), {"question", "cutoff", "comparison_rule"}
            )
            self.assertEqual(
                evidence.digest(w.json_bytes(p)), r["first_request_sha256"]
            )

    def test_current_cap_stops_before_provider_or_reads(self):
        d = Decimal
        with (
            tempfile.TemporaryDirectory() as t,
            self.assertRaisesRegex(ValueError, "funding"),
        ):
            pilot.launch(
                d("140"),
                d("4"),
                d("2"),
                pilot.registration(),
                lambda: self.fail("credential path touched"),
                directory=Path(t),
                accounting=lambda: {
                    "settled_estimate_usd": "138.9301349",
                    "outstanding_usd": "0.008229375",
                },
                cache=Path(t) / "missing",
            )

    def test_refuse_missing_and_zero_score_failures(self):
        row = {
            "case": "a",
            "arm": "team",
            "pre": 0.5,
            "post": 0.5,
            "status": "complete",
            "cost_usd": "0.10",
        }
        with self.assertRaises(ValueError):
            pilot.paired_gate([row], expected_ids=["a"])
        with self.assertRaises(ValueError):
            pilot.paired_gate(
                [row, {**row, "arm": "single", "status": "withheld"}],
                expected_ids=["a"],
            )
        result = pilot.paired_gate(
            [row, {**row, "arm": "single", "status": "withheld", "pre": 0, "post": 0}],
            expected_ids=["a"],
        )
        self.assertEqual(result["pre_paired_difference"], 0.5)
        self.assertFalse(result["authorizes_full_run"])

    def test_anonymization_hides_assignments_and_materials(self):
        results = {
            (t["case"], t["arm"]): {"state": "withheld"} for t in pilot.schedule()
        }
        # Withheld papers receive a blank and remain in the paired denominator.
        packets, key = checks.blind_packets(results, b"frozen local test key")
        self.assertEqual(len(packets), 8)
        self.assertFalse(any("arm" in p or "team" in p for p in packets.values()))
        self.assertTrue(all(not p["memo"] for p in packets.values()))
        self.assertEqual(set(key), set(packets))


class MeteredPilotTests(unittest.TestCase):
    def setUp(self):
        self.task, self.library = demo.case()
        self.ticket = {
            "case": "disney-contract",
            "arm": "team",
            "question": self.task.question,
            "cutoff": self.task.cutoff,
            "cap_usd": "0.25",
            "registration": "offline-test",
        }
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dest = Path(self.tmp.name) / self.ticket["case"] / self.ticket["arm"]

    def provider(self, fail=False):
        class Provider:
            def __init__(self):
                self.counted = 0
                self.generated = 0

            def count(self, prompt):
                self.counted += 1
                return 100

            def generate(self, payload):
                self.generated += 1
                if fail:
                    raise TimeoutError("Simulated unknown dispatch")
                stages = {
                    "Plan": "orchestrator.plan",
                    "Research": "research.evidence",
                    "Draft": "lead.memo",
                    "OutlookNotes": "forecast.analyze",
                    "FocusedOutlookNotes": "forecast.analyze",
                    "Review": "review.initial",
                }
                stage = stages[payload["text"]["format"]["name"]]
                output = demo.response(stage, payload, payload["max_output_tokens"])
                body = {
                    "status": "completed",
                    "id": f"fixture-{self.generated}",
                    "model": payload["model"],
                    "service_tier": "default",
                    "usage": {
                        "input_tokens": 100,
                        "input_tokens_details": {"cached_tokens": 0},
                        "output_tokens": 80,
                        "total_tokens": 180,
                    },
                    "output": [
                        {
                            "role": "assistant",
                            "type": "message",
                            "content": [{"type": "output_text", "text": output}],
                        }
                    ],
                }
                return Result(body, f"fixture-request-{self.generated}", 0)

        return Provider()

    def test_mock_transport_settles_and_resume_cannot_double_charge(self):
        with patch.object(pilot, "schedule", return_value=[self.ticket]):
            provider = self.provider()
            first, cost = pilot.run_assignment(
                self.ticket, self.dest, provider, self.library
            )
            self.assertGreater(cost, 0)  # simulated ledger only
            self.assertEqual(provider.generated, 5)
            second_provider = self.provider()
            again, replay_cost = pilot.run_assignment(
                self.ticket, self.dest, second_provider, self.library
            )
            self.assertEqual((replay_cost, again), (cost, first))
            self.assertEqual(
                (second_provider.counted, second_provider.generated), (0, 0)
            )

    def test_web_mode_binds_replays_and_detects_changed_search_before_dispatch(self):
        from evaluations.financegym_v2.web_session import WebSession

        ticket = {**self.ticket, "source_mode": "public-web"}
        folder = self.dest.parent / "web-team"
        session = WebSession(self.task, folder)
        with (
            patch.object(pilot, "schedule", return_value=[ticket]),
            patch("evaluations.financegym_v2.web_session.PublicGateway") as transport,
        ):
            search = transport.return_value
            search.health = []
            search.return_value = self.library
            first_provider = self.provider()
            first = pilot.run_assignment(ticket, self.dest, first_provider, session)
            self.assertEqual(first[0]["state"], "complete")
            self.assertEqual(first_provider.generated, 5)
            self.assertEqual(search.call_count, 1)
            args = search.call_args.args
            self.assertTrue(args[0][0].query)
            self.assertEqual(args[1], self.task.cutoff)
            self.assertEqual(search.library, [])
            transport.side_effect = AssertionError("Replay opened public web")
            second_provider = self.provider()
            self.assertEqual(
                pilot.run_assignment(
                    ticket, self.dest, second_provider, WebSession(self.task, folder)
                ),
                first,
            )
            self.assertEqual(second_provider.generated, 0)
            record = json.loads((self.dest / "run.json").read_bytes())
            (key,) = record["web_receipts"]
            receipt = folder / (key + ".json")
            body = json.loads(receipt.read_bytes())
            self.assertEqual(body["request"]["max_date"], self.task.cutoff)
            self.assertTrue(body["passages"])
            body["passages"][0]["text"] = "edited after release"
            receipt.write_text(json.dumps(body))
            with self.assertRaisesRegex(ValueError, "receipt changed"):
                pilot.run_assignment(
                    ticket, self.dest, second_provider, WebSession(self.task, folder)
                )
            self.assertEqual(second_provider.generated, 0)

    def test_interrupted_dispatch_preserves_reservation_on_resume(self):
        with patch.object(pilot, "schedule", return_value=[self.ticket]):
            with self.assertRaises(TimeoutError):
                pilot.run_assignment(
                    self.ticket, self.dest, self.provider(fail=True), self.library
                )
            saved = json.loads((self.dest / "run.json").read_bytes())
            self.assertGreater(Decimal(saved["unreconciled_reservation_usd"]), 0)
            retry = self.provider()
            with self.assertRaisesRegex(ValueError, "Unconfirmed provider dispatch"):
                pilot.run_assignment(self.ticket, self.dest, retry, self.library)
            self.assertEqual((retry.counted, retry.generated), (0, 0))

    def test_dispatch_rejects_future_corpus_or_alternate_path(self):
        with patch.object(pilot, "schedule", return_value=[self.ticket]):
            provider = self.provider()
            for directory, lib in [
                (
                    self.dest,
                    self.library + [replace(self.library[0], available="2026-06-09")],
                ),
                (self.dest.parent / "another-run", self.library),
            ]:
                with self.assertRaises(ValueError):
                    pilot.run_assignment(self.ticket, directory, provider, lib)
            self.assertEqual(provider.counted, 0)

    def changed_provider(self, transform):
        provider = self.provider()
        generate = provider.generate

        def changed(payload):
            reply = generate(payload)
            transform(reply.body, payload)
            return reply

        provider.generate = changed
        return provider

    def test_billed_incomplete_or_refusal_finishes_once(self):
        def incomplete(body, payload):
            body.update(
                status="incomplete", incomplete_details={"reason": "max_output_tokens"}
            )

        def refused(body, payload):
            body["output"][0]["content"] = [
                {"type": "refusal", "refusal": "No response"}
            ]

        with patch.object(pilot, "schedule", return_value=[self.ticket]):
            for change in (incomplete, refused):
                dest = (
                    self.dest.parent.parent
                    / change.__name__
                    / self.ticket["case"]
                    / self.ticket["arm"]
                )
                with self.subTest(change=change.__name__):
                    provider = self.changed_provider(change)
                    result, paid = pilot.run_assignment(
                        self.ticket, dest, provider, self.library
                    )
                    self.assertEqual(result["state"], "failed")
                    self.assertEqual(provider.generated, 1)
                    self.assertGreater(paid, 0)
                    retry = self.provider()
                    self.assertEqual(
                        pilot.run_assignment(self.ticket, dest, retry, self.library),
                        (result, paid),
                    )
                    self.assertEqual((retry.counted, retry.generated), (0, 0))

    def test_billed_invalid_planner_finishes_after_one_correction(self):
        def bad_anchor(body, payload):
            item = body["output"][0]["content"][0]
            obj = json.loads(item["text"])
            obj["needs"][0]["anchor"] = "unrelated request"
            item["text"] = json.dumps(obj)

        with patch.object(pilot, "schedule", return_value=[self.ticket]):
            provider = self.changed_provider(bad_anchor)
            result, paid = pilot.run_assignment(
                self.ticket, self.dest, provider, self.library
            )
            self.assertEqual(result["state"], "failed")
            self.assertEqual(provider.generated, 2)
            self.assertGreater(paid, 0)

    def test_corrupted_released_memo_is_detected_before_replay(self):
        with patch.object(pilot, "schedule", return_value=[self.ticket]):
            pilot.run_assignment(self.ticket, self.dest, self.provider(), self.library)
            path = self.dest / "result.json"
            altered = json.loads(path.read_bytes())
            altered["memo"] += " altered conclusion"
            path.write_text(json.dumps(altered))
            with self.assertRaisesRegex(ValueError, "result|research state|receipt"):
                pilot.run_assignment(
                    self.ticket, self.dest, self.provider(), self.library
                )

    def test_recover_incomplete_private_receipt_after_interruption(self):
        provider = self.changed_provider(
            lambda body, payload: body.update(status="incomplete")
        )
        with patch.object(pilot, "schedule", return_value=[self.ticket]):
            with (
                patch.object(
                    pilot.Meter,
                    "settle",
                    side_effect=OSError("crash before settlement"),
                ),
                self.assertRaises(OSError),
            ):
                pilot.run_assignment(self.ticket, self.dest, provider, self.library)
            retry = self.provider()
            result, cost = pilot.run_assignment(
                self.ticket, self.dest, retry, self.library
            )
            self.assertEqual(result["state"], "failed")
            self.assertGreater(cost, 0)
            self.assertEqual((retry.counted, retry.generated), (0, 0))
            ids = self.dest / "provider-ids.json"
            ids.write_text("{}")
            with self.assertRaisesRegex(ValueError, "receipt"):
                pilot.run_assignment(self.ticket, self.dest, retry, self.library)
            self.assertEqual(retry.generated, 0)

    def test_billed_duplicate_writer_or_unknown_review_does_not_strand_assignment(self):
        def bad_draft(body, payload):
            if payload["text"]["format"]["name"] == "Draft":
                item = body["output"][0]["content"][0]
                data = json.loads(item["text"])
                data["answers"].append(data["answers"][0])
                item["text"] = json.dumps(data)

        def bad_review(body, payload):
            if payload["text"]["format"]["name"] == "Review":
                item = body["output"][0]["content"][0]
                data = json.loads(item["text"])
                data["checks"][0]["item"] = "R40000"
                item["text"] = json.dumps(data)

        with patch.object(pilot, "schedule", return_value=[self.ticket]):
            for change in (bad_draft, bad_review):
                dest = (
                    self.dest.parent.parent
                    / change.__name__
                    / self.ticket["case"]
                    / self.ticket["arm"]
                )
                result, cost = pilot.run_assignment(
                    self.ticket, dest, self.changed_provider(change), self.library
                )
                self.assertEqual(result["state"], "failed")
                self.assertGreater(cost, 0)
                self.assertEqual(
                    result["reasons"]["assignment"], ["ModelContractError"]
                )

    def test_one_fixable_identifier_error_keeps_the_report(self):
        broken = set()

        def once(body, payload):
            name = payload["text"]["format"]["name"]
            if name in {"Draft", "Review"} and name not in broken:
                broken.add(name)
                item = body["output"][0]["content"][0]
                data = json.loads(item["text"])
                field = "answers" if name == "Draft" else "checks"
                data[field].append(data[field][0])
                item["text"] = json.dumps(data)

        with patch.object(pilot, "schedule", return_value=[self.ticket]):
            provider = self.changed_provider(once)
            result, paid = pilot.run_assignment(
                self.ticket, self.dest, provider, self.library
            )
            # The duplicate answer still requires a corrected draft. An identical
            # attestation coalesces without another billable reviewer call.
            self.assertEqual((result["state"], provider.generated), ("complete", 6))
            self.assertLessEqual(paid, pilot.PER_ARM)

    def test_preflight_last_ticket_before_transport_or_first_ticket(self):
        first = {**self.ticket, "case": "first-unstarted"}
        opts = {
            "directory": self.dest.parent.parent,
            "accounting": lambda: {"settled_estimate_usd": "0", "outstanding_usd": "0"},
        }
        with patch.object(pilot, "schedule", return_value=[first, self.ticket]):
            pilot.run_assignment(self.ticket, self.dest, self.provider(), self.library)
            call = lambda: pilot.launch(
                Decimal(10),
                Decimal(4),
                Decimal(2),
                self.ticket["registration"],
                lambda: self.fail("late corruption opened the provider"),
                **opts,
            )
            with (
                patch.object(pilot, "local_passages", return_value=self.library[:-1]),
                self.assertRaisesRegex(ValueError, "corpus"),
            ):
                call()
            result = self.dest / "result.json"
            updated = json.loads(result.read_bytes())
            updated["question"] = first["case"]
            result.write_text(json.dumps(updated))
            with self.assertRaisesRegex(ValueError, "result"):
                call()
            result.unlink()
            with self.assertRaisesRegex(ValueError, "regular file"):
                call()
            self.assertFalse((self.dest.parent.parent / first["case"]).exists())

    def test_final_receipt_before_seal_recovers_without_funding_or_provider(self):
        with (
            patch.object(pilot, "schedule", return_value=[self.ticket]),
            patch.object(pilot, "local_passages", return_value=self.library),
        ):
            with (
                patch.object(
                    pilot, "finish", side_effect=OSError("interrupted before report")
                ),
                self.assertRaises(OSError),
            ):
                pilot.run_assignment(
                    self.ticket, self.dest, self.provider(), self.library
                )
            opts = {
                "directory": self.dest.parent.parent,
                "accounting": lambda: {
                    "settled_estimate_usd": "0",
                    "outstanding_usd": "0",
                },
            }
            result = pilot.launch(
                Decimal(1),
                Decimal(0),
                Decimal(0),
                self.ticket["registration"],
                lambda: self.fail("recovery opened a transport"),
                **opts,
            )
            self.assertEqual(result["disney-contract/team"]["state"], "complete")
            self.assertTrue((self.dest / "result.json").is_file())

    def test_interrupted_budget_decision_keeps_its_zero_and_never_redispatches(self):
        from evaluations.financegym_v2 import checkpoint

        ticket = {**self.ticket, "arm": "single"}
        folder = self.dest.parent / "single"
        provider = self.provider()
        provider.count = lambda prompt: 271000
        with patch.object(pilot, "schedule", return_value=[ticket]):
            with (
                patch.object(
                    checkpoint,
                    "publish",
                    side_effect=OSError("interrupted at result write"),
                ),
                self.assertRaises(OSError),
            ):
                pilot.run_assignment(ticket, folder, provider, self.library)
            record = json.loads((folder / "run.json").read_bytes())
            self.assertEqual(record["finishing"]["state"], "failed")
            retry = self.provider()
            result, cost = pilot.run_assignment(ticket, folder, retry, self.library)
            self.assertEqual(result["reasons"]["assignment"], ["BudgetExhausted"])
            self.assertEqual((cost, retry.counted, retry.generated), (0, 0, 0))
            self.assertNotIn(
                "finishing", json.loads((folder / "run.json").read_bytes())
            )


class SemanticMutationTests(unittest.TestCase):
    def test_single_fact_cannot_swap_month_or_sign(self):
        t = w.Task("How did March retail activity change?", "2025-06-17")
        s = "Retail volume rose 0.9% in March."
        p = {"P1": {"text": s, "url": "https://statistics.example/release"}}
        for text in [
            "Retail volume rose {{P1|0.9%}} in April.",
            "Retail volume fell {{P1|0.9%}} in March.",
        ]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                w.compile_claim(
                    w.Claim(mode="fact", text=text, citations=[ref("P1", s)]), t, p, {}
                )

    def test_watchlist_never_passes_as_base_case(self):
        def mutate(stage, prompt, raw):
            obj = json.loads(raw)
            if stage == "lead.memo":
                obj["outlook"]["base_case"]["text"] = (
                    "I would monitor the appraisal process closely."
                )
            return json.dumps(obj)

        result, _ = run_demo(mutate, repair=False)
        self.assertIn("base_case", result["reasons"])

    def test_hidden_evaluator_never_appears_in_any_request(self):
        t, lib = demo.case()
        future = replace(
            lib[0],
            title="HIDDEN TITLE 40921",
            url="https://private.example/outcome",
            available="2025-06-09",
            text="EVALUATOR ONLY 88291",
        )

        def ask(stage, prompt, limit):
            raw = json.dumps(prompt)
            for marker in [
                "HIDDEN TITLE",
                "private.example",
                "EVALUATOR ONLY",
                "expected_outcome",
            ]:
                self.assertNotIn(marker, raw)
            return demo.response(stage, prompt, limit)

        self.assertEqual(
            w.research(t, lambda j, c: [*lib, future], ask)["state"], "complete"
        )


class BlindGradesTests(unittest.TestCase):
    def examples(self):
        from evaluations.financegym_v2.evaluator import scoring

        answer = "The committee lowered the target range by half a percentage point."
        direction = "If inflation continues to cool, the range is likely to move lower at the next meeting."
        memo = (
            f"# Research\n\n## Answer\n\n{answer} [P1, p. 1](<https://example.test/source.pdf>)\n"
            f"\n## Outlook\n\n**Base case.** {direction} [P1, p. 1](<https://example.test/source.pdf>)\n"
        )
        memo += "**Alternative.** A different reading of inflation could point to a higher range.\n"
        packets = {
            alias: {"memo": memo, "cutoff": "2024-09-19"}
            for alias in ("paper-a", "paper-b")
        }
        key = {
            alias: {"case": "fomc-2024sep", "arm": arm, "status": "complete"}
            for alias, arm in zip(packets, ("single", "team"), strict=True)
        }
        sheets = scoring.score_sheets(packets, key)
        for sheet in sheets.values():
            for item in [*sheet["pre"], *sheet["forecast"].values()]:
                item["points"] = 0
            sheet["pre"][1].update(points=2, witness=answer)
            sheet["forecast"]["direction"].update(points=4, witness=direction)
            sheet["predicted_direction"] = "lower"
        return packets, key, sheets, dict.fromkeys(packets, "0.01")

    def test_positive_marks_require_prose_in_the_right_section(self):
        from evaluations.financegym_v2.evaluator import scoring

        packets, key, sheets, costs = self.examples()
        score = scoring.aggregate(packets, key, sheets, costs)
        self.assertEqual(score["rows"][0]["pre"], 2 / 12)
        self.assertEqual(score["rows"][0]["post"], 0.6)
        old = sheets["paper-a"]["forecast"]["direction"]["witness"]
        for witness in (
            ".",
            "Base case.",
            "## Outlook",
            "P1, p. 1",
            "https://example.test/source.pdf",
            "could point to a higher range",
            sheets["paper-a"]["pre"][1]["witness"],
        ):
            with self.subTest(witness=witness):
                sheets["paper-a"]["forecast"]["direction"]["witness"] = witness
                with self.assertRaisesRegex(ValueError, "prose"):
                    scoring.aggregate(packets, key, sheets, costs)
        sheets["paper-a"]["forecast"]["direction"]["witness"] = old
        sheets["paper-a"]["predicted_direction"] = "undetermined"
        with self.assertRaisesRegex(ValueError, "direction"):
            scoring.aggregate(packets, key, sheets, costs)

    def test_operator_seals_once_before_reveal_and_recovers_after_interruption(self):
        from evaluations.financegym_v2.evaluator import grade, scoring
        from scripts.run_checkpoint import own_run

        packets, key, sheets, costs = self.examples()
        raw = w.json_bytes(sheets)
        with tempfile.TemporaryDirectory() as td:
            private = Path(td)
            seal = private / "signed-grades.json"
            with patch.object(
                grade, "compare_grades", side_effect=OSError("outcome unavailable")
            ):
                with self.assertRaises(OSError):
                    grade.seal_and_score(private, packets, key, raw, costs)
                self.assertEqual(seal.read_bytes(), raw)
            self.assertFalse((private / "comparison.json").exists())
            with (
                own_run(private),
                self.assertRaisesRegex(ValueError, "Another process"),
            ):
                grade.seal_and_score(private, packets, key, raw, costs)
            result = grade.seal_and_score(private, packets, key, raw, costs)
            self.assertEqual(result, scoring.aggregate(packets, key, sheets, costs))
            sheets["paper-a"]["pre"][1]["points"] = 4
            with self.assertRaisesRegex(ValueError, "already sealed"):
                grade.seal_and_score(private, packets, key, w.json_bytes(sheets), costs)
            self.assertEqual(seal.read_bytes(), raw)

    def test_invalid_or_ambiguous_grades_cannot_seal_or_open_outcome_key(self):
        from evaluations.financegym_v2.evaluator import grade

        packets, key, sheets, costs = self.examples()
        sheets["paper-a"]["pre"][1]["witness"] = "a missing quote"
        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(
                grade,
                "compare_grades",
                side_effect=AssertionError("invalid grades opened outcomes"),
            ),
        ):
            for raw in (w.json_bytes(sheets), b'{"paper-a": {}, "paper-a": {}}'):
                with self.assertRaises(ValueError):
                    grade.seal_and_score(Path(td), packets, key, raw, costs)
            self.assertFalse((Path(td) / "signed-grades.json").exists())

    def test_blank_packets_keep_cost_and_score_zero(self):
        from evaluations.financegym_v2.evaluator import scoring

        assignments = {
            (t["case"], t["arm"]): {"state": "withheld"} for t in pilot.schedule()
        }
        packets, key = checks.blind_packets(assignments, b"operator-held test mapping")
        sheets = scoring.score_sheets(packets, key)
        self.assertNotIn("predicted_outcome", str(sheets))
        for sheet in sheets.values():
            for item in [*sheet["pre"], *sheet["forecast"].values()]:
                item["points"] = 0
            sheet["predicted_direction"] = "undetermined"
        costs = dict.fromkeys(sheets, "0.01")
        result = scoring.aggregate(packets, key, sheets, costs)
        self.assertEqual(sum(r["post"] for r in result["rows"]), 0)
        self.assertEqual(len(result["rows"]), 8)
        sheets[next(iter(sheets))]["pre"][0].update(
            points=4, witness="fabricated witness"
        )
        with self.assertRaises(ValueError):
            scoring.aggregate(packets, key, sheets, costs)


class QualifiedTests(unittest.TestCase):
    def test_grounded_partial_answer_with_complete_outlook_keeps_scoped_status(self):
        def partial(stage, prompt, raw):
            obj = json.loads(raw)
            if stage.startswith("review."):
                obj["checks"][1]["grade"] = "partial"
            return json.dumps(obj)

        r, _ = run_demo(partial)
        self.assertEqual(r["state"], "qualified")
        self.assertIn("R2", r["reasons"])
        self.assertIn("## Outlook", w.release(r))
        r["state"] = "complete"
        with self.assertRaises(ValueError):
            w.release(r)


class FullScheduleTests(unittest.TestCase):
    def test_whole_funded_schedule_exhaustion_grading_and_resume_offline(self):
        self.exercise_funded_schedule("registered")

    def test_public_web_schedule_exhaustion_grading_and_resume_offline(self):
        self.exercise_funded_schedule("public-web")

    def exercise_funded_schedule(self, source_mode):
        from evaluations.financegym_v2.evaluator import grade, scoring

        class OverLimit:
            def __init__(self):
                self.counts = 0

            def count(self, prompt):
                self.counts += 1
                return 271000

            def generate(self, payload):
                # The low-cost planner may afford its first request. Supply an honest as-of plan.
                data = json.loads(payload["input"])
                if payload["text"]["format"]["name"] != "Plan":
                    raise AssertionError("Expensive writer must not dispatch")
                q = data["question"]
                plan = {
                    "requires_calculation": False,
                    "needs": [
                        {
                            "anchor": q[:40],
                            "question": q[:180],
                            "search": {
                                "query": q[:180],
                                "titles": [],
                                "filing_terms": "",
                            },
                        }
                    ],
                }
                return Result(
                    {
                        "id": f"simulated-{self.counts}",
                        "status": "completed",
                        "model": payload["model"],
                        "service_tier": "default",
                        "usage": {
                            "input_tokens": 271000,
                            "input_tokens_details": {"cached_tokens": 0},
                            "output_tokens": 70,
                            "total_tokens": 271070,
                        },
                        "output": [
                            {
                                "role": "assistant",
                                "type": "message",
                                "content": [
                                    {"type": "output_text", "text": json.dumps(plan)}
                                ],
                            }
                        ],
                    },
                    "simulated-request",
                    0,
                )

        provider = OverLimit()
        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(pilot, "local_passages", return_value=[]) as library,
            patch(
                "evaluations.financegym_v2.web_session.PublicGateway"
            ) as gateway_factory,
        ):
            gateway_factory.return_value.health = []
            gateway_factory.return_value.return_value = []
            opts = {
                "directory": Path(td),
                "source_mode": source_mode,
                "accounting": lambda: {
                    "settled_estimate_usd": "0",
                    "outstanding_usd": "0",
                },
            }
            funded = (
                Decimal(10),
                Decimal(4),
                Decimal(2),
                pilot.schedule(source_mode)[0]["registration"],
            )
            answers = pilot.launch(*funded, lambda: provider, **opts)
            if source_mode == "public-web":
                library.assert_not_called()
                self.assertGreater(gateway_factory.return_value.call_count, 0)
            gateway_factory.side_effect = AssertionError(
                "Replay opened a network gateway"
            )
            self.assertEqual(len(answers), 8)
            self.assertEqual(
                {r["state"] for r in answers.values()}, {"failed", "withheld"}
            )
            replay = pilot.launch(
                *funded, lambda: self.fail("Replayed trial opened provider"), **opts
            )
            self.assertEqual(replay, answers)
            records, costs = grade.assemble(Path(td), source_mode)
            masked, key = checks.blind_packets(records, b"private offline fixture key")
            sheets = scoring.score_sheets(masked, key)
            for sheet in sheets.values():
                sheet["predicted_direction"] = "undetermined"
                for item in [*sheet["pre"], *sheet["forecast"].values()]:
                    item["points"] = 0
            measured = {k: costs[(v["case"], v["arm"])] for k, v in key.items()}
            result = scoring.aggregate(masked, key, sheets, measured)
            self.assertFalse(result["paired"]["enough_for_broader_trial"])
            self.assertEqual(len(result["rows"]), 8)

            # Exercise the operator's normal command entries over the same eight durable runs.
            export = Path(td) / "grading"
            with patch.object(grade, "RUNS", Path(td)), redirect_stdout(io.StringIO()):
                grade.main(["prepare", str(export), "--source-mode", source_mode])
                reader = export / "reader"
                self.assertEqual(
                    {p.name for p in reader.iterdir()},
                    {"reports.json", "sheet.json", "grading-guide.md"},
                )
                raw = (reader / "sheet.json").read_text()
                future = json.loads((checks.HERE / "editions.json").read_bytes())
                self.assertTrue(all(row["url"] not in raw for row in future))
                sheets = json.loads(raw)
                for sheet in sheets.values():
                    for it in sheet["pre"]:
                        self.assertTrue(
                            it["source_url"].endswith(f"#page={it['page']}")
                        )
                        self.assertEqual(len(it["edition_sha256"]), 64)
                    for it in [*sheet["pre"], *sheet["forecast"].values()]:
                        it["points"] = 0
                    sheet["predicted_direction"] = "undetermined"
                graded = reader / "graded.json"
                graded.write_bytes(w.json_bytes(sheets))
                grade.main(
                    [
                        "score",
                        str(export),
                        "--graded-sheet",
                        str(graded),
                        "--source-mode",
                        source_mode,
                    ]
                )
                report = json.loads((export / "operator/comparison.json").read_bytes())
                self.assertEqual(
                    (len(report["rows"]), report["file_sha256"]),
                    (8, evidence.digest(graded.read_bytes())),
                )


class GatewayFailureTests(unittest.TestCase):
    def test_archive_outage_still_tries_publishers_and_keeps_checked_base_results(self):
        task, library = demo.case()
        query = core.Search(query="announced payment", titles=[], filing_terms="")
        edition = {
            "kind": "wikimedia_revision",
            "title": "Recorded revision",
            "url": "https://en.wikipedia.org/w/index.php?oldid=12345",
            "available": "2020-01-01",
            "blocks": ["This passage was received before the research cutoff."],
            "proof": {
                "original_sha256": "a" * 64,
                "revision": 12345,
                "timestamp": "2020-01-01T12:00:00Z",
            },
        }
        base = {
            "sources": [edition],
            "request": {"max_date": task.cutoff},
            "service_failures": {},
        }
        with tempfile.TemporaryDirectory() as tmp:
            g = gateway.PublicGateway(task, Path(tmp), Path(tmp))
            g.library = library
            with (
                patch.object(
                    g.archive, "search", side_effect=URLError("connection refused")
                ),
                patch.object(
                    g.archive.underlying,
                    "search",
                    side_effect=[base, URLError("unavailable")],
                ),
                patch.object(gateway, "candidates", return_value=[]) as discover,
            ):
                result = g([query], task.cutoff)
                self.assertIn(edition["url"], {p.url for p in result})
                self.assertEqual(g.health[-1]["failures"]["archive_reopen"], "URLError")
                self.assertEqual(g([query], task.cutoff), library)
                self.assertEqual(g.health[-1]["failures"]["archive_search"], "URLError")
                self.assertEqual(discover.call_count, 1)
            with (
                patch.object(
                    g.archive,
                    "search",
                    side_effect=gateway.CaseError("changed edition"),
                ),
                self.assertRaises(gateway.CaseError),
            ):
                g([query], task.cutoff)

    def test_publisher_transport_rejects_partial_redirected_or_oversized_bytes(self):
        url = "https://www.berkshirehathaway.com/news/mar2122.pdf"
        for response_url, status, body in (
            (url, 206, b"abc"),
            (url.replace("mar2122", "aug0324"), 200, b"abc"),
            (url, 200, b"abcd"),
        ):
            with (
                self.subTest(url=response_url, status=status, size=len(body)),
                patch(
                    "urllib.request.OpenerDirector.open",
                    return_value=addinfourl(io.BytesIO(body), {}, response_url, status),
                ),
                self.assertRaises(ValueError),
            ):
                evidence.publisher_bytes(url, max_bytes=3)

    def test_newer_pdf_served_at_older_url_cannot_reach_agent(self):
        task = w.Task("What did Berkshire announce?", "2018-08-05")
        job = core.Search(query="Berkshire release", titles=[], filing_terms="")
        old = "https://www.berkshirehathaway.com/news/aug0418.pdf"
        with ZipFile(
            evidence.ROOT.parent / "paired/development-sources.zip"
        ) as archive:
            later = archive.read(
                "objects/ffce878009a08c3914a517d10707574dcf5230e730692498fb09ffccf46bd392.pdf"
            )
        search = {
            "request": {"max_date": task.cutoff},
            "sources": [],
            "service_failures": {},
        }
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            g = gateway.PublicGateway(task, folder, folder)
            g.library = []
            with (
                patch.object(g.archive, "search", return_value=search),
                patch.object(gateway, "candidates", return_value=[old]),
                patch(
                    "urllib.request.OpenerDirector.open",
                    return_value=addinfourl(io.BytesIO(later), {}, old, 200),
                ),
            ):
                self.assertEqual(g([job], task.cutoff), [])
            self.assertEqual(
                g.health[0]["failures"].get("www.berkshirehathaway.com"), "ValueError"
            )
            self.assertEqual(list(folder.glob("*.pdf")), [])
        self.assertIsNone(
            gateway.direct_edition(
                "https://www.nintendo.co.jp/ir/pdf/2026/241105e.pdf", "2024-11-06"
            )
        )

    def test_default_transport_admits_original_and_preserves_original_failed_receipt(
        self,
    ):
        task = w.Task("What terms did the merger parties announce?", "2022-03-22")
        query = core.Search(
            query="Berkshire Alleghany merger terms", titles=[], filing_terms=""
        )
        url = "https://www.berkshirehathaway.com/news/mar2122.pdf"
        sha = "ffce878009a08c3914a517d10707574dcf5230e730692498fb09ffccf46bd392"
        with ZipFile(
            evidence.ROOT.parent / "paired/development-sources.zip"
        ) as archive:
            raw = archive.read(f"objects/{sha}.pdf")
        self.assertEqual(evidence.digest(raw), sha)
        urls = [
            "https://www.berkshirehathaway.com/news/aug0324.pdf",
            "https://example.test/old.pdf",
            url,
        ]
        search = {
            "request": {"max_date": task.cutoff},
            "sources": [],
            "service_failures": {},
        }
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            legacy = folder / (
                "publishers-"
                + evidence.digest(w.json_bytes([task.cutoff, query.query]))
                + ".json"
            )
            prior = w.json_bytes(
                {"entries": [], "failures": {"www.berkshirehathaway.com": "CaseError"}}
            )
            legacy.write_bytes(prior)
            g = gateway.PublicGateway(task, folder, folder)
            g.library = []

            def respond(opener, request, **kwargs):
                self.assertEqual(request.full_url, url)
                self.assertTrue(
                    any(isinstance(h, evidence.NoRedirect) for h in opener.handlers)
                )
                return addinfourl(io.BytesIO(raw), {}, url, 200)

            with (
                patch.object(g.archive, "search", return_value=search),
                patch.object(gateway, "candidates", return_value=urls) as discover,
                patch(
                    "urllib.request.OpenerDirector.open",
                    autospec=True,
                    side_effect=respond,
                ) as transport,
            ):
                result = g([query], task.cutoff)
                self.assertEqual({p.edition for p in result}, {url})
                self.assertTrue(any("Alleghany" in p.text for p in result))
                self.assertEqual(g.health[0]["direct_editions"], 1)
                self.assertEqual((folder / (sha + ".pdf")).read_bytes(), raw)
                self.assertEqual(legacy.read_bytes(), prior)
                self.assertEqual(result, g([query], task.cutoff))
                self.assertEqual((transport.call_count, discover.call_count), (1, 1))

    def test_bad_publisher_response_keeps_existing_dated_evidence(self):
        task, lib = demo.case()
        html = b"<html>Publisher temporarily unavailable</html>"
        url = (
            "https://www.federalreserve.gov/monetarypolicy/files/monetary20190918a1.pdf"
        )
        with tempfile.TemporaryDirectory() as t:
            g = gateway.PublicGateway(task, Path(t), Path(t), http=lambda *a, **k: html)
            g.library = lib
            search = {
                "request": {"max_date": task.cutoff},
                "sources": [],
                "service_failures": {},
            }
            job = core.Search(
                query="federal funds decision", titles=[], filing_terms=""
            )
            with (
                patch.object(g.archive, "search", return_value=search),
                patch.object(gateway, "candidates", return_value=[url]),
            ):
                self.assertEqual(g([job], task.cutoff), lib)
            self.assertIn("www.federalreserve.gov", g.health[0]["failures"])
