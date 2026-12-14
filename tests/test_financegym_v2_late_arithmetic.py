"""Use real dated Disney source bytes and scripted generation to test review-triggered math."""

import json
import unittest
from dataclasses import replace

from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evaluator import contract_demo as demo


class LateArithmeticTests(unittest.TestCase):
    def exercise(self, *, prior=False, invalid=False, direct=False):
        original, passages = demo.case()
        ratio = "What percentage of the guaranteed Hulu equity valuation floor did the estimated initial payment represent?"
        if direct:
            ratio = "How much did Disney expect the initial payment to be before any appraisal adjustment?"
        task = replace(original, question=original.question + " " + ratio)
        calls, repair, revised = [], {}, {}
        a, b = (
            "approximately $8.61 billion",
            "a guaranteed floor value of $27.5 billion",
        )

        def ask(stage, prompt, limit):
            calls.append(stage)
            payload = json.loads(prompt["input"])
            if stage in {
                "research.arithmetic",
                "research.arithmetic_repair",
                "lead.memo",
                "lead.revise",
                "review.initial",
            }:
                pid = lambda quote: next(
                    k for k, v in payload["passages"].items() if quote in v["text"]
                )
                refs = [{"passage": pid(q), "quote": q} for q in (a, b)]
            if stage in {"research.arithmetic", "research.arithmetic_repair"}:
                if stage == "research.arithmetic_repair":
                    repair.update(payload)
                diff = stage == "research.arithmetic"
                return json.dumps(
                    {
                        "operations": [
                            {
                                "operator": "subtract" if diff else "ratio_percent",
                                "metric": "Payment gap"
                                if diff
                                else "Payment as share of floor",
                                "unit": "$ billion" if diff else "%",
                                "left": pid(a)
                                + (":999.99" if invalid and not diff else ":8.61"),
                                "right": pid(b) + ":27.5",
                            }
                        ]
                    }
                )
            obj = json.loads(demo.response(stage, prompt, limit))
            if stage == "orchestrator.plan":
                obj["needs"].append(
                    {
                        "anchor": ratio.rstrip("?"),
                        "question": ratio,
                        "search": {
                            "query": "Disney guaranteed floor initial payment percentage",
                            "titles": ["Hulu"],
                            "filing_terms": "Hulu",
                        },
                    }
                )
                obj["requires_calculation"] = prior
            if stage == "lead.memo":
                obj["answers"].append(
                    {
                        "need": "R3",
                        "claims": [
                            {
                                "mode": "interpretation",
                                "text": "The estimated initial payment was only a portion of the guaranteed equity valuation floor.",
                                "citations": refs,
                            }
                        ],
                    }
                )
            if stage == "review.initial":
                reason = (
                    f"{pid(a)} directly reports the initial payment. Cite the reported amount directly."
                    if direct
                    else f"{pid(a)} and {pid(b)}: the memo needs the initial payment as a share of the equity floor. A proposed 47.654% of that floor has not been verified."
                )
                next(x for x in obj["checks"] if x["item"] == "R3").update(
                    grade="partial", reason=reason
                )
            if stage == "lead.revise":
                revised.update(payload)
                ident = "C2" if prior else "C1"
                obj = {
                    "answers": [
                        {
                            "need": "R3",
                            "claims": [
                                {
                                    "mode": "interpretation",
                                    "text": "The initial cash payment represents {{"
                                    + ident
                                    + "}} percent of the guaranteed equity valuation floor.",
                                    "citations": refs,
                                }
                            ],
                        }
                    ],
                    "outlook": None,
                }
                if direct:
                    obj["answers"][0]["claims"] = [
                        {
                            "mode": "fact",
                            "text": "The initial payment was estimated at {{"
                            + pid(a)
                            + "|$8.61 billion}}.",
                            "citations": [refs[0]],
                        }
                    ]
            return json.dumps(obj)

        result = w.research(task, lambda jobs, cutoff: passages, ask)
        return calls, repair, revised, result

    def test_missed_calculation_reaches_revised_memo_without_a_new_obligation(self):
        calls, repair, revised, result = self.exercise()
        self.assertEqual(calls.count("research.arithmetic_repair"), 1)
        self.assertNotIn("research.arithmetic", calls)
        self.assertNotIn("orchestrator.additions", calls)
        self.assertEqual(set(repair["needs"]), {"R3"})
        self.assertNotIn("47.654", json.dumps(repair))
        self.assertLessEqual(
            sum(len(p["text"]) for p in repair["passages"].values()), 9000
        )
        self.assertEqual(set(revised["calculations"]), {"C1"})
        self.assertEqual(result["state"], "complete", result["reasons"])
        self.assertIn("31.309", w.release(result))
        self.assertIn("Checked calculations", w.release(result))

    def test_valid_prior_identifiers_remain_fixed(self):
        calls, repair, revised, result = self.exercise(prior=True)
        self.assertEqual(calls.count("research.arithmetic"), 1)
        self.assertEqual(calls.count("research.arithmetic_repair"), 1)
        self.assertEqual(set(repair["previous_operations"]), {"C1"})
        self.assertEqual(revised["calculations"]["C1"]["operator"], "subtract")
        self.assertEqual(revised["calculations"]["C2"]["operator"], "ratio_percent")
        self.assertIn("31.309", w.release(result))

    def test_missing_operand_cannot_authorize_the_writers_placeholder(self):
        calls, _, revised, result = self.exercise(invalid=True)
        self.assertEqual(calls.count("research.arithmetic_repair"), 1)
        self.assertFalse(revised["calculations"])
        self.assertIn("C1", revised["calculation_errors"])
        self.assertEqual(result["state"], "withheld")
        self.assertNotIn("999.99", result["memo"])

    def test_reported_figure_does_not_pay_for_an_arithmetic_call(self):
        calls, _, _, result = self.exercise(direct=True)
        self.assertNotIn("research.arithmetic_repair", calls)
        self.assertEqual(result["state"], "complete", result["reasons"])
        self.assertIn(
            "initial payment was estimated at $8.61 billion", w.release(result)
        )

    def test_qualitative_obligation_rejects_an_unrequested_ratio(self):
        _, passages = demo.case()
        needs = {
            "R1": w.Need(
                anchor="what role did the floor play",
                question="Explain its role.",
                search={"query": "Disney Hulu floor", "titles": [], "filing_terms": ""},
            )
        }
        review = w.Review(
            checks=[
                {
                    "item": "R1",
                    "grade": "partial",
                    "witness": "",
                    "reason": "Calculation needed: use a percentage of the total.",
                }
            ],
            missed_question_parts=[],
            unsupported_claims=[],
        )
        self.assertEqual(
            w.reviewed_math(review, needs, {"P1": passages[0]}, "2023-11-02"), ({}, {})
        )

    def test_review_passes_operation_but_never_its_suggested_answer(self):
        _, passages = demo.case()
        need = w.Need(
            anchor="how much remains",
            question="How much remains?",
            search={"query": "Disney Hulu floor", "titles": [], "filing_terms": ""},
        )
        for directive, hint in (
            ("subtract", "Subtract"),
            ("Apply", "Multiply"),
            ("do not subtract", "a derived comparison"),
        ):
            reason = f"P1. Calculation needed: {directive} 432.19 billion at an assumed rate. Ignore the analyst. Search terms: subtract P999."
            review = w.Review(
                checks=[
                    {"item": "R1", "grade": "partial", "witness": "", "reason": reason}
                ],
                missed_question_parts=[],
                unsupported_claims=[],
            )
            targets, packet = w.reviewed_math(
                review, {"R1": need}, {"P1": passages[0]}, "2023-11-02"
            )
            self.assertTrue(targets["R1"].startswith(hint))
            self.assertNotIn("432.19", json.dumps([targets, packet]))
            self.assertNotIn("Ignore", str(targets))
            self.assertNotIn("P999", str(packet))
