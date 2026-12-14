"""Adaptive routing, accounting and verification on pre-cutoff fixtures."""

import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from evaluations.financegym import runner
from evaluations.financegym_v2 import batch_recovery
from evaluations.financegym_v2 import forecast_budget as fb
from evaluations.financegym_v2 import model_meter as m
from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.dispatch_trace import Meter
from evaluations.financegym_v2.evaluator import contract_demo
from scripts.disney_hulu_case import CaseError
from scripts.research_team import new_record
from scripts.sol_provider import ASTRA, MODEL_RATES, BudgetExhausted


class AstraControls(unittest.TestCase):
    def test_two_roles_and_every_recheck_are_pinned(self):
        for stage in (
            "forecast.analyze",
            "review.initial",
            "review.recheck",
            "review.recheck.format",
        ):
            self.assertEqual(m.stage_model(stage, "adaptive"), "gpt-6.3-astra")
            self.assertEqual(m.stage_model(stage, "team"), "gpt-6.2-sol")
        for stage in (
            "research.arithmetic",
            "research.evidence",
            "orchestrator.plan",
            "research.arithmetic_repair",
        ):
            self.assertEqual(m.stage_model(stage, "adaptive"), "gpt-6-luna")
        for stage in ("lead.memo", "lead.revise", "lead.revise.format"):
            self.assertEqual(m.stage_model(stage, "adaptive"), "gpt-6.2-sol")
        self.assertNotIn(m.ASTRA_63, MODEL_RATES)
        self.assertEqual(
            runner.locked()["runtime"]["rates_usd_per_million"], MODEL_RATES
        )
        self.assertEqual(ASTRA, "gpt-6.2-astra")
        with self.assertRaises(CaseError):
            m.stage_model("grade.answers", "adaptive")

    def test_mismatch_refused_before_count_or_dispatch(self):
        with TemporaryDirectory() as d:
            directory = Path(d) / "adaptive"
            sender = Mock()
            rec = new_record(
                {"ticket": {"arm": "adaptive"}}, directory, Decimal("0.85")
            )
            meter = Meter(directory, rec, sender)
            with self.assertRaisesRegex(CaseError, "role"):
                meter("review.initial", {"model": w.MODEL}, 2000)
            sender.count.assert_not_called()
            sender.generate.assert_not_called()

    def test_astra_price_caching_and_legacy_response_rejection(self):
        body = {
            "service_tier": "default",
            "model": m.ASTRA_63,
            "usage": {
                "input_tokens": 10000,
                "output_tokens": 1000,
                "input_tokens_details": {
                    "cached_tokens": 2000,
                    "cache_write_tokens": 1000,
                },
            },
        }
        self.assertEqual(
            m.usage_cost(body, expected_model=m.ASTRA_63), Decimal(".1068")
        )
        self.assertEqual(m.reservation_cost(10000, 1000, m.ASTRA_63), Decimal(".14"))
        with self.assertRaises(BudgetExhausted):
            m.reserve(
                10000, Decimal(".13999"), max_output_tokens=1000, model=m.ASTRA_63
            )
        with self.assertRaises(CaseError):
            m.usage_cost({**body, "model": ASTRA}, expected_model=m.ASTRA_63)
        with self.assertRaises(CaseError):
            m.usage_cost(
                {**body, "service_tier": "priority"}, expected_model=m.ASTRA_63
            )
        meta = {"last_review_input_tokens": 9000, "last_review_output_tokens": 1100}
        a, b, c = batch_recovery.allowances(meta, 2, 1, arm="adaptive")
        self.assertEqual(c, m.reservation_cost(9000 + a + 512, b, m.ASTRA_63))

    def test_issued_outlook_cannot_substitute_for_actual_growth(self):
        _, rows = contract_demo.case()
        q = "Will Sample infrastructure revenue growth accelerate next quarter?"
        source = replace(
            rows[0],
            title="Sample quarterly results",
            publisher="Sample",
            text="Management expects infrastructure sales to grow by 50%.",
        )
        actual = replace(
            source,
            kind="wayback",
            text="Cloud infrastructure revenue was up 37% last quarter.",
            edition="https://example.org/2",
        )
        late = replace(
            actual,
            available="2025-11-19",
            text="Cloud infrastructure sales were up 69%.",
        )
        other = replace(
            actual,
            title="Different corporation",
            publisher="Different",
            text="Infrastructure revenue was up 93%.",
        )
        cutoff = source.available
        self.assertEqual(
            fb.comparisons(q, {"P1": source}, [late, other, actual], cutoff), [actual]
        )
        gap = fb.decide(q, {}, {"P1": source, "P2": late}, cutoff, ["open"])
        self.assertTrue(gap["comparison_missing"])
        self.assertEqual(gap["action"], "search")
        counter = replace(
            actual,
            text="Q2 cloud infrastructure revenue was up 37% after 31% in Q1. Capacity constraints remain despite more orders.",
        )
        duplicate = replace(
            counter, text=counter.text.replace("Q1", "the second quarter")
        )
        self.assertTrue(
            fb.decide(q, {}, {"P1": source, "P2": duplicate}, cutoff, ["open"])[
                "comparison_missing"
            ]
        )
        decision = fb.decide(q, {}, {"P1": source, "P2": counter}, cutoff, ["open"])
        self.assertEqual((decision["action"], decision["effort"]), ("reason", "medium"))
        self.assertFalse(decision["comparison_missing"])

    def test_forecast_and_reviewer_on_actual_payloads(self):
        task, rows = contract_demo.case()
        got = {}

        def ask(stage, prompt, limit, **kw):
            got[stage] = prompt["model"]
            return contract_demo.response(stage, prompt, limit)

        result = w.research(task, lambda jobs, cutoff: rows, ask, arm="adaptive")
        self.assertEqual(result["state"], "complete")
        self.assertEqual(got["review.initial"], m.ASTRA_63)
        self.assertEqual(got["forecast.analyze"], m.ASTRA_63)
        self.assertEqual(got["lead.memo"], w.MODEL)
        self.assertEqual(got["research.evidence"], m.LUNA)
