import json
import unittest
from types import SimpleNamespace

from evaluations.financegym_v2 import consequences, forecasting, workflow
from evaluations.financegym_v2.evaluator import contract_demo


def route(text, *anchors, cutoff="2023-11-02", paraphrase="What needs explaining?"):
    needs = {
        f"R{i}": SimpleNamespace(anchor=a, question=paraphrase)
        for i, a in enumerate(anchors, 1)
    }
    return consequences.obligations(text, cutoff, needs)


class ConsequenceTests(unittest.TestCase):
    def test_long_subject_and_two_targets_preserve_their_separate_destinations(self):
        q = "How will the removal of the largest customer after the merger affect market share and operating margins, given last year's outlook?"
        self.assertEqual(
            route(
                q,
                "market share",
                "operating margins",
                "largest customer",
                "last year's outlook",
            ),
            {"R1": "market share", "R2": "operating margins"},
        )
        self.assertFalse(
            forecasting.targets(
                {
                    "R1": SimpleNamespace(
                        anchor="market share", question="Explain market share."
                    )
                }
            )
        )

    def test_reported_forecast_and_historical_performance_stay_as_of(self):
        questions = [
            "What did the board expect to earn in 2026?",
            "What is management's forecast for 2027?",
            "Given the outlook for 2026, how did the price move in 2022?",
            "How has the contract impacted the company’s long-term positioning?",
            "How does the balance sheet compare with its peers, given plans for 2026?",
            "Could you please explain what the company reported in March?",
        ]
        for q in questions:
            with self.subTest(q=q):
                self.assertEqual(
                    route(q, q, paraphrase="Predict the future outlook."), {}
                )

    def test_source_scope_survives_a_blanket_anchor_and_a_date_in_the_premise(self):
        q = "What did the bank report, and how could losses on office loans affect liquidity by 2025?"
        self.assertEqual(
            route(q, q, "What did the bank report", "liquidity"),
            {"R1": "liquidity by 2025", "R3": "liquidity"},
        )
        q = "How does the contract affect borrowing capacity through 2026?"
        self.assertIn("R1", route(q, q, cutoff="2024-01-01"))
        self.assertEqual(route(q, q, cutoff="2027-01-01"), {})

    def test_uncertain_event_and_directional_verb_keep_their_target(self):
        q = "Can extra lease revenue offset the margin lost on vacant malls?"
        self.assertIn("offset the margin", route(q, q)["R1"])
        q = "To what extent does valuation depend on the company securing approval next spring?"
        self.assertEqual(
            set(route(q, "the company securing approval", "valuation")), {"R1"}
        )
        q = "How do these flows inform deal closing certainty?"
        self.assertIn("closing certainty", route(q, q)["R1"])
        for q in [
            "What did management report about closing certainty?",
            "How does valuation depend on the current tax rate?",
        ]:
            self.assertEqual(route(q, q), {})

    def test_researcher_writer_and_independent_review_receive_the_same_requested_effect(
        self,
    ):
        task, library = contract_demo.case()
        for arm in ["team", "single"]:
            seen = {}

            def ask(stage, prompt, limit, seen=seen):
                ctx = json.loads(prompt["input"])
                seen[stage] = ctx.get("forward_obligations")
                return contract_demo.response(stage, prompt, limit)

            result = workflow.research(task, lambda jobs, cutoff: library, ask, arm=arm)
            self.assertEqual(result["state"], "complete")
            for s in ["research.evidence", "lead.memo", "review.initial"] + (
                ["forecast.analyze"] if arm == "team" else []
            ):
                self.assertEqual(set(seen[s]), {"R2"})
                self.assertIn("final amount", seen[s]["R2"])
            self.assertIsNone(seen["orchestrator.plan"])

    def test_new_reviewer_obligation_reaches_repair_and_recheck(self):
        task, library = contract_demo.case()
        seen = {}

        def ask(stage, prompt, limit):
            ctx = json.loads(prompt["input"])
            seen[stage] = ctx.get("forward_obligations", {})
            if stage == "orchestrator.additions":
                plan = json.loads(
                    contract_demo.response("orchestrator.plan", prompt, limit)
                )
                need = plan["needs"][1]
                need.update(
                    anchor="final amount",
                    question="What would the appraisal change about the final amount?",
                )
                plan["needs"] = [need]
                return json.dumps(plan)
            obj = json.loads(contract_demo.response(stage, prompt, limit))
            if stage == "review.initial":
                obj["missed_question_parts"] = ["final amount"]
            return json.dumps(obj)

        workflow.research(task, lambda jobs, cutoff: library, ask)
        self.assertNotIn("R3", seen["review.initial"])
        self.assertEqual(seen["lead.revise"]["R3"], "final amount")
        self.assertEqual(seen["review.recheck"]["R3"], "final amount")
