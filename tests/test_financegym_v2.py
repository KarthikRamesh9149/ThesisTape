"""Unpaid contract, integrity, point-in-time and funding tests for the new candidate."""

import copy
import json
import tempfile
import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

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


class PilotTests(unittest.TestCase):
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
            patch.object(pilot, "local_passages", return_value=[]),
        ):
            opts = {
                "directory": Path(td),
                "accounting": lambda: {
                    "settled_estimate_usd": "0",
                    "outstanding_usd": "0",
                },
            }
            funded = (Decimal(10), Decimal(4), Decimal(2), pilot.registration())
            answers = pilot.launch(*funded, lambda: provider, **opts)
            self.assertEqual(len(answers), 8)
            self.assertEqual(
                {r["state"] for r in answers.values()}, {"failed", "withheld"}
            )
            replay = pilot.launch(
                *funded, lambda: self.fail("Replayed trial opened provider"), **opts
            )
            self.assertEqual(replay, answers)
            records, costs = grade.assemble(Path(td))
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


class GatewayFailureTests(unittest.TestCase):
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
