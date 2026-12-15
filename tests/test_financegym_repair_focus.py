"""Repairs must preserve the verified record and still earn release."""

import json
import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from evaluations.financegym_v2 import batch_recovery, repair_focus
from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evaluator import contract_demo
from evaluations.financegym_v2.prompt_packet import review_text
from scripts.disney_hulu_case import CaseError


class FocusedRepair(unittest.TestCase):
    def test_late_omission_adds_to_previously_reviewed_answer(self):
        def fact(text):
            return w.Claim(
                mode="fact",
                text=text,
                citations=[{"passage": "P1", "quote": "Original agreement"}],
            )

        direct = fact("The initial payment is an estimate.")
        additional = fact("The appraisal may change the price.")
        draft = w.Draft(answers=[w.Answer(need="R1", claims=[direct])], outlook=None)
        for update in ([additional], [direct, additional]):
            patch = batch_recovery.RecoveryPatch(
                edits=[{"item": "R1", "claims": update}]
            )
            after = batch_recovery.apply_correction(
                draft, patch, {"R1"}, append_only={"R1"}
            )
            self.assertEqual(after.answers[0].claims, [direct, additional])
            self.assertEqual(draft.answers[0].claims, [direct])

    def test_same_dated_table_row_precedes_a_chart_and_other_editions(self):
        task, docs = contract_demo.case()
        original = replace(
            docs[0],
            kind="publisher_pdf",
            locator="p. 6",
            text="Consolidated results for the quarter, amounts in thousands.",
        )
        chart = replace(
            original,
            text="Inventory orders chart for the quarter. Orders and inventory rose.",
        )
        row = replace(
            original,
            text="Inventory orders 105,403 103,401 102,422 0.9 0.5 as reported.",
        )
        other = replace(
            row,
            edition="https://example.org/other",
            text=row.text.replace("105,403", "106,435"),
        )
        key = "Quarter inventory orders"
        needs = {
            "R1": w.Need(
                anchor="orders",
                question="How did orders move?",
                search={"query": key, "titles": [], "filing_terms": ""},
            )
        }
        review = w.Review(checks=[], unsupported_claims=[], missed_question_parts=[])
        evidence = {"P1": original}
        added = repair_focus.acquire(
            review,
            needs,
            w.FIELDS,
            task,
            evidence,
            [chart, other, row],
            [key],
            self.fail,
            {"R1"},
        )
        self.assertEqual(evidence[added["R1"][0]], row)

    def test_gap_search_ignores_promotions_and_reuses_one_table_for_two_items(self):
        task, docs = contract_demo.case()
        query = "Disney Hulu customer subscriber growth"
        need = w.Need(
            anchor="Hulu",
            question="Which subscriptions changed?",
            search={"query": query, "titles": ["Disney Hulu"], "filing_terms": ""},
        )
        review = w.Review(checks=[], unsupported_claims=[], missed_question_parts=[])
        candidates = [
            replace(docs[0], text=text)
            for text in (
                "Subscribe to our Disney Hulu customer subscriber growth updates.",
                "Disney Hulu's customer service team supplied general information.",
                "Disney Hulu customer subscriber growth accelerated on higher renewals.",
            )
        ]
        evidence = {"P1": docs[0], "P3": docs[1]}
        before = dict(evidence)
        needs = {"R1": need, "R2": need}
        additions = repair_focus.acquire(
            review,
            needs,
            w.FIELDS,
            task,
            evidence,
            candidates,
            [query],
            self.fail,
            set(needs),
        )
        self.assertEqual(additions, {"R1": ["P4"], "R2": ["P4"]})
        self.assertEqual(evidence, {**before, "P4": candidates[-1]})

    def test_existing_operands_go_to_calculator_not_repeated_search(self):
        task, _ = contract_demo.case()
        needs = {
            "R1": w.Need(
                anchor="Hulu",
                question="What share of the floor?",
                search={
                    "query": "valuation floor",
                    "titles": ["Hulu"],
                    "filing_terms": "",
                },
            )
        }
        vote = w.Verdict(
            item="R1",
            grade="partial",
            witness="The price was unknown",
            reason="Calculation needed: divide the estimate in P2 by the floor in P1.",
        )
        review = w.Review(
            checks=[vote], unsupported_claims=[], missed_question_parts=[]
        )
        self.assertEqual(
            repair_focus.repair_queries(review, needs, w.FIELDS, task, {"R1"}), {}
        )
        self.assertTrue(repair_focus.needs_calculation(review, needs, {}))
        self.assertFalse(
            repair_focus.needs_calculation(review, needs, {"C1": {"amount": "30"}})
        )
        review.checks[0].reason += " Search terms: Disney missing valuation"
        queries = repair_focus.repair_queries(review, needs, w.FIELDS, task, {"R1"})
        self.assertEqual(queries["R1"].query, "Disney missing valuation")

    def exercise(self, *, funded=True):
        task, docs = contract_demo.case()
        query = "Disney Hulu prior agreement"
        extra = replace(
            docs[0],
            edition="https://example.org/prior",
            url="https://example.org/prior",
            text="The prior Disney Hulu agreement describes the joint appraisal process.",
        )
        calls = {}

        def discover(jobs, cutoff):
            self.assertEqual(cutoff, task.cutoff)
            if query in [j.query for j in jobs]:
                self.assertEqual([j.query for j in jobs], [query])
                return [
                    extra,
                    replace(
                        extra,
                        text="Later Disney Hulu settlement.",
                        available="2025-06-09",
                    ),
                ]
            return docs

        def ask(stage, prompt, limit, **kwargs):
            calls[stage] = json.loads(prompt["input"])
            data = json.loads(contract_demo.response(stage, prompt, limit))
            if stage == "lead.memo":
                data["answers"][1]["claims"].pop()
            if stage == "review.initial":
                next(v for v in data["checks"] if v["item"] == "R2").update(
                    grade="partial",
                    reason="Explain the price adjustment. Search terms: " + query,
                )
            if stage == "lead.revise":
                schema = prompt["text"]["format"]["schema"]
                self.assertEqual(schema["properties"]["answers"]["maxItems"], 1)
                self.assertEqual(
                    schema["$defs"]["Answer"]["properties"]["need"]["enum"], ["R2"]
                )
                if not funded:
                    return None
                data["answers"] = data["answers"][1:]
                data["answers"][0]["claims"].pop(0)
                data["outlook"] = None
            return json.dumps(data)

        result = w.research(task, discover, ask, arm="adaptive")
        patch = calls["lead.revise"]
        self.assertEqual(patch["editable_answers"], ["R2"])
        self.assertNotIn("current_memo", patch)
        self.assertIn("R1", patch["current_items"])
        self.assertEqual(set(patch["new_passages_by_gap"]), {"R2"})
        (pid,) = patch["new_passages_by_gap"]["R2"]
        self.assertEqual(patch["passages"][pid]["text"], extra.text)
        self.assertNotIn("Later Disney Hulu", str(patch))
        self.assertEqual(
            result["history"][0]["repair_scope"]["new_passages"], {"R2": [pid]}
        )
        return result, calls

    def test_one_answer_patch_preserves_sources_and_fully_rechecks(self):
        result, calls = self.exercise()
        first, last = result["history"]
        self.assertEqual(result["state"], "complete", result["reasons"])
        self.assertEqual(w.release(result), review_text(calls["review.recheck"]))
        self.assertIn("final price was still unknown", result["memo"])
        self.assertIn("all of Hulu", result["memo"])
        self.assertEqual(
            calls["review.initial"]["item_text"]["R1"],
            calls["review.recheck"]["item_text"]["R1"],
        )
        self.assertEqual(set(first["retained_answers"]), {"R1"})
        self.assertEqual(set(last["retained_answers"]), {"R1", "R2"})
        self.assertEqual(
            first["retained_answers"]["R1"], last["retained_answers"]["R1"]
        )
        self.assertTrue(first["claims"].keys() <= last["claims"].keys())
        for cid, claim in first["claims"].items():
            self.assertEqual(claim["sources"], last["claims"][cid]["sources"])
        result["memo"] += "changed after review"
        with self.assertRaises(ValueError):
            w.release(result)

    def test_no_budget_preserves_private_record_without_certifying_new_sources(self):
        result, calls = self.exercise(funded=False)
        self.assertNotIn("review.recheck", calls)
        self.assertEqual(result["state"], "withheld")
        self.assertEqual(result["memo"], review_text(calls["review.initial"]))
        self.assertNotIn("prior Disney Hulu", str(result["evidence"]))
        self.assertTrue(result["history"][-1]["revision_unfunded"])
        with self.assertRaises(ValueError):
            w.release(result)

    def test_search_only_disputed_gaps_and_reuse_archived_hits(self):
        task, docs = contract_demo.case()
        need = w.Need(
            anchor="Hulu",
            question="What did Disney expect?",
            search={
                "query": "Disney capital calls",
                "titles": ["Hulu"],
                "filing_terms": "",
            },
        )

        def check(key, query, grade="partial"):
            return w.Verdict(
                item=key,
                grade=grade,
                witness="A witness",
                reason="Search terms: " + query,
            )

        checks = [
            check("R1", "Already answered", "direct"),
            check("R2", "Prior agreement"),
            check("R3", "Hulu appraisal"),
            check("R4", "Deferred payment"),
            check("R5", "Later transaction"),
            check("R6", "Hulu price $789 billion"),
            check("R7", "Settlement in 2025"),
            check("R99", "Unknown item"),
        ]
        review = w.Review(
            checks=checks, unsupported_claims=[], missed_question_parts=[]
        )
        needs = {f"R{i}": need for i in range(1, 8)}
        evidence = {"P1": docs[0]}

        def row(text):
            return replace(docs[0], text=text)

        seen = []

        def lookup(jobs, cutoff):
            seen.extend(j.query for j in jobs)
            self.assertEqual(cutoff, task.cutoff)
            return [
                row("The Hulu appraisal uses an independent third party."),
                row("The deferred payment depends on final consideration."),
                row("The weather is fine in Toronto."),
                replace(
                    row("Final Hulu appraisal settlement amount."),
                    available="2025-06-09",
                ),
            ]

        old = row("The prior agreement documents the rights of the parties.")
        candidates = [old, replace(old, locator="Second location")]
        delta = repair_focus.acquire(
            review,
            needs,
            w.FIELDS,
            task,
            evidence,
            candidates,
            [" PRIOR  AGREEMENT "],
            lookup,
            (),
        )
        self.assertEqual(seen, ["Hulu appraisal", "Deferred payment"])
        self.assertEqual(set(delta), {"R2", "R3", "R4", "R5"})
        self.assertEqual(delta["R2"], ["P2"])
        self.assertEqual(delta["R5"], [])
        self.assertEqual(evidence["P1"], docs[0])
        self.assertEqual(evidence["P2"], old)
        self.assertEqual(len(evidence), 4)
        self.assertTrue(all(p.available <= task.cutoff for p in evidence.values()))

    def test_only_explicit_source_gaps_block_same_archive_writer(self):
        task, docs = contract_demo.case()
        review = w.Review(
            checks=[
                w.Verdict(
                    item="R1",
                    grade="wrong",
                    witness="Calculation",
                    reason="Recompute the difference from the two existing rows.",
                )
            ],
            missed_question_parts=[],
            unsupported_claims=[],
        )
        evidence = {"P1": docs[0]}
        self.assertFalse(repair_focus.needs_external_evidence(review, {"R1"}))
        self.assertEqual(
            repair_focus.acquire(
                review, {}, ["R1"], task, evidence, [], [], self.fail, ()
            ),
            {},
        )
        review.checks[0].reason = "Missing input. Search terms: Disney agreement"
        self.assertFalse(repair_focus.needs_external_evidence(review, {"R2"}))
        self.assertTrue(repair_focus.needs_external_evidence(review, {"R1"}))
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "child"
            row = {"arm": "adaptive", "cap_usd": "0.45"}
            for flag in (
                "requires_new_evidence",
                "requires_new_calculation",
                "revision_unfunded",
            ):
                parent = dict.fromkeys(["memo", "needs", "evidence", "reasons"], True)
                parent["history"] = [{flag: True}]
                args = (
                    folder,
                    row,
                    None,
                    SimpleNamespace(spent=Decimal("0.2")),
                    parent,
                )
                self.assertIsNone(batch_recovery.inspect_job(*args, None))
                with self.assertRaisesRegex(CaseError, "Ineligible recovery"):
                    batch_recovery.inspect_job(*args, "existing")
