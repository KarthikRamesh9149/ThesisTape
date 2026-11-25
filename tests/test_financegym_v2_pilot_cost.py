import unittest
from decimal import Decimal

from evaluations.financegym_v2.evaluator.pilot_cost import commitments


class PilotCostTests(unittest.TestCase):
    def test_peaks_use_settled_plus_open_reservations_and_protected_funds(self):
        record = {
            "estimated_model_cost_usd": "0.13",
            "events": [
                ["reserve", "a"],
                ["reserve", "b"],
                ["settle", "a"],
                ["settle", "b"],
                ["reserve", "review"],
                ["settle", "review"],
            ],
            "calls": {
                "a": {"reservation_usd": "0.07", "estimated_model_cost_usd": "0.05"},
                "b": {"reservation_usd": "0.09", "estimated_model_cost_usd": "0.06"},
                "review": {
                    "reservation_usd": "0.05",
                    "protected_usd": "0.005",
                    "estimated_model_cost_usd": "0.02",
                },
            },
        }
        self.assertEqual(
            commitments(record),
            {
                "a": Decimal("0.07"),
                "b": Decimal("0.16"),
                "review": Decimal("0.165"),
            },
        )

    def test_pending_dispatch_cannot_produce_feasibility_claim(self):
        with self.assertRaisesRegex(ValueError, "Unsettled"):
            commitments(
                {
                    "events": [["reserve", "a"]],
                    "calls": {"a": {"reservation_usd": "0.1"}},
                    "estimated_model_cost_usd": "0",
                }
            )
