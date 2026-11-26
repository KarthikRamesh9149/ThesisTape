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
    def test_forecast_after_an_interruption_or_a_comparison_of_two_existing_forecasts(
        self,
    ):
        for q in (
            "How will a new hub, following last month's approval, influence margins and traffic through 2027?",
            "How are bookings, as projected by the port, reshaping margins and traffic through 2027?",
        ):
            with self.subTest(q=q):
                self.assertEqual(
                    route(q, q), {"R1": "margins and traffic through 2027"}
                )
        q = "How do the port's tonnage forecasts compare with the railway's freight projections through year-end 2025?"
        self.assertEqual(route(q, q, cutoff="2025-05-29"), {})
        q = "What effect could the port's recent strike have on cash flow given the new lease terms?"
        self.assertEqual(route(q, q), {"R1": "cash flow"})
        q = "How will a given price change affect operating margins?"
        self.assertEqual(route(q, q), {"R1": "operating margins"})

    def test_verbatim_benchmark_and_calendar_boundary_survive_partial_anchors(self):
        q = "How will new ships affect cash flow and competitive positioning relative to coastal rail, given last year's strike?"
        self.assertEqual(
            route(q, "cash flow", "competitive positioning", "last year's strike"),
            {
                "R1": "cash flow",
                "R2": "competitive positioning relative to coastal rail",
            },
        )
        q = "How is the investment influencing margins through the first half of 2025?"
        self.assertEqual(
            route(q, q, cutoff="2025-06-29"),
            {"R1": "margins through the first half of 2025"},
        )
        self.assertEqual(route(q, q, cutoff="2025-06-30"), {})

    def test_achieving_a_future_target_differs_from_a_previously_reported_target(self):
        for q in (
            "Under what economic conditions is the fund likely to suspend redemptions?",
            "How effectively is the group using its distribution network to achieve its projected earnings?",
            "Does the loan provide sufficient capital to fund a second factory?",
        ):
            with self.subTest(q=q):
                self.assertTrue(route(q, q))
        q = "What projected earnings did the group report when it opened the factory?"
        self.assertEqual(route(q, q), {})

    def test_nominal_projection_and_causal_basis_stay_separate(self):
        q = "Given last month's unit sales, what is the projected effect of a possible rail stoppage on inventory turnover and rental income?"
        self.assertEqual(
            route(q, q, "last month's unit sales", "rail stoppage"),
            {"R1": "inventory turnover and rental income"},
        )
        q = "How should a downward revision to the outlook affect the company's ability to fund dividends?"
        self.assertEqual(
            route(q, q, "downward revision"),
            {"R1": "the company's ability to fund dividends"},
        )
        q = "How might a new tenant offset the financial impact of the previously announced warehouse closure?"
        self.assertIn("offset the financial impact", route(q, q)["R1"])

    def test_observed_and_attributed_forecasts_stay_in_the_historical_answer(self):
        for q in (
            "What is the projected growth according to the original guidance?",
            "How will margins change according to the bank?",
            "According to the bank, what is the projected impact of floods on insured losses?",
            "What potential risks did the issuer disclose in its annual report?",
            "What impact did management report on its long-term margins?",
            "Does the ownership change suggest a view consistent with the current earnings trajectory?",
            "How do prior price target revisions reflect the share price ahead of the vote?",
        ):
            with self.subTest(q=q):
                self.assertEqual(route(q, q), {})
        q = "According to management, what is the projected margin, and how will higher rent affect liquidity?"
        self.assertEqual(route(q, q, "projected margin"), {"R1": "liquidity"})
        q = "As reported by the bank, demand fell. What is the projected impact of a strike on unit margins?"
        self.assertEqual(route(q, q), {"R1": "unit margins"})
        q = "How could the proposed levy affect imports and employment according to the trade ministry's analysis?"
        self.assertEqual(route(q, q), {"R1": "imports and employment"})

    def test_exposure_and_same_year_horizon_respect_the_cutoff(self):
        q = "How do shipping restrictions influence exchange rates through year-end 2025?"
        self.assertIn("exchange rates", route(q, q, cutoff="2025-10-15")["R1"])
        self.assertEqual(route(q, q, cutoff="2025-12-31"), {})
        q = "To what extent do cancellations threaten capacity and cash flow?"
        self.assertIn("threaten capacity and cash flow", route(q, q)["R1"])
        q = "What were the factors behind the potential reopening as reported by management?"
        self.assertEqual(route(q, q), {})

    def test_likelihood_can_precede_the_verb_and_passive_targets_precede_the_cause(
        self,
    ):
        q = "How is an export quota likely to affect unit margins and sales volume, following the ministry's announcement?"
        self.assertEqual(
            route(q, q, "the ministry's announcement"),
            {"R1": "unit margins and sales volume"},
        )
        q = "How will operating margins be affected by higher freight charges, particularly given the margin guidance?"
        self.assertEqual(
            route(q, q, "freight charges", "margin guidance"),
            {"R1": "operating margins"},
        )

    def test_separates_prospective_exposure_from_observed_or_reported_risk(self):
        for q, target in (
            (
                "What risk does a new covenant pose to debt refinancing?",
                "debt refinancing",
            ),
            (
                "How does the rating review alter the threat of a downgrade?",
                "threat of a downgrade",
            ),
            (
                "How is the new plant positioning the company to capture export demand?",
                "capture export demand",
            ),
            (
                "How does the change complicate the path to a public listing?",
                "path to a public listing",
            ),
            (
                "How should investors assess the policy rate trajectory as it moves toward a stated terminal rate?",
                "policy rate trajectory",
            ),
        ):
            with self.subTest(q=q):
                self.assertIn(target, route(q, q)["R1"])
        for q in (
            "Which risks were listed in the previous filing, including the risk of a downgrade?",
            "What execution risks did the annual report disclose?",
            "What risks does management list for its pipeline?",
            "How did the risk of a downgrade affect yields last year?",
            "How does the risk of default affect today's accounting accrual?",
        ):
            with self.subTest(q=q):
                self.assertEqual(route(q, q), {})

    def test_cause_only_anchor_may_forward_only_an_original_consequence_it_explicitly_asks_about(
        self,
    ):
        q = "How will advance orders influence its ability to refinance debt and recover rental income?"
        anchor = "advance orders"
        self.assertEqual(
            route(
                q,
                anchor,
                paraphrase="Could advance orders support the ability to refinance debt and recover rental income?",
            ),
            {"R1": "ability to refinance debt and recover rental income"},
        )
        self.assertEqual(
            route(q, anchor, paraphrase="Can this issuer recover rental income?"),
            {"R1": "recover rental income"},
        )
        for paraphrase in (
            "Did advance orders rise?",
            "What will happen to profit?",
            "Can it recover rental incomes?",
        ):
            self.assertEqual(route(q, anchor, paraphrase=paraphrase), {})
        q = "What was last year's sales volume, and how will advance orders influence operating cash flow?"
        self.assertEqual(
            route(q, "sales volume", paraphrase="Will operating cash flow improve?"), {}
        )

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
