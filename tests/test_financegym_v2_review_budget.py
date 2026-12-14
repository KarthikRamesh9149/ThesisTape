import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from evaluations.financegym_v2 import review_budget, workflow
from scripts.research_team import new_record
from scripts.sol_provider import MODEL, BudgetExhausted, Result
from scripts.team_meter import Meter, verify_ledger
from scripts.team_report import typed_prompt


class CountedTransport:
    def __init__(self):
        self.counts = 0
        self.generations = []

    def count(self, _):
        self.counts += 1
        return 8821

    def generate(self, payload):
        self.generations.append(payload["max_output_tokens"])
        return Result(
            {
                "id": "local-review",
                "model": MODEL,
                "status": "completed",
                "service_tier": "default",
                "usage": {
                    "input_tokens": 8821,
                    "input_tokens_details": {},
                    "output_tokens": 900,
                },
                "output": [
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": "{}"}],
                    }
                ],
            },
            "local-request",
            0,
        )


class ReviewBudgetTests(unittest.TestCase):
    def meter(self, remaining):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = Path(tmp.name) / "team"
        transport = CountedTransport()
        m = Meter(p, new_record({}, p, Decimal(remaining)), transport)
        review_budget.protect(m)
        wrapper = m.provider
        review_budget.protect(m)
        self.assertIs(m.provider, wrapper)
        return m, transport

    def test_observed_short_review_is_stopped_before_reservation_or_generation(self):
        m, t = self.meter("0.0298191")
        prompt = typed_prompt(MODEL, workflow.REVIEW, {"needs": {}}, workflow.Review)
        with self.assertRaises(BudgetExhausted):
            m("review.initial", prompt, 2700)
        self.assertEqual((t.counts, t.generations), (1, []))
        self.assertEqual((m.record["calls"], m.pending), ({}, {}))

    def test_registered_case_floor_can_fund_the_full_review_after_the_same_draft(self):
        m, t = self.meter("0.0858191")
        prompt = typed_prompt(MODEL, workflow.REVIEW, {"needs": {}}, workflow.Review)
        self.assertEqual(m("review.initial", prompt, 2700), "{}")
        self.assertEqual((t.counts, t.generations), (1, [2700]))
        self.assertFalse(verify_ledger(m.record)[1])
