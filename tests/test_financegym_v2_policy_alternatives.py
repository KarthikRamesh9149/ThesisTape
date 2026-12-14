import unittest

from evaluations.financegym_v2 import forecasting
from evaluations.financegym_v2.workflow import Task


class PolicyAlternativeTests(unittest.TestCase):
    question = (
        "Forecast whether the Riksbank policy rate will be lower, unchanged or higher "
        "in November. Give the size and direction of the next move."
    )
    base = "If the recovery follows the outlook, my base case for the November announcement is a cut of 0.25 percentage points from September’s 3.25 per cent."

    def findings(self, alternative, base=None):
        blocks = {
            "base_case": [{"text": base or self.base}],
            "alternative": [{"text": alternative}],
        }
        return forecasting.diagnostic(Task(self.question, "2024-09-26"), {}, blocks)

    def test_priced_moves_in_the_same_direction_can_be_distinct(self):
        for size in (
            "a November cut of 0.5 percentage points",
            "a 50-basis-point cut",
            "a half-point cut",
            "a cut of 50 bps",
        ):
            with self.subTest(size=size):
                self.assertNotIn(
                    "alternative",
                    self.findings(
                        f"If recovery stalls, {size} becomes more plausible."
                    ),
                )

    def test_different_units_do_not_make_the_same_move_different(self):
        for text in (
            "a quarter-point cut",
            "a 25 bp cut",
            "a cut of 0.25 percentage points",
            "a 25-basis-point cut because a larger tax cut might follow",
        ):
            with self.subTest(text=text):
                self.assertIn(
                    "alternative",
                    self.findings(f"If activity weakens, {text} is plausible."),
                )

    def test_comparison_is_between_decisions_for_the_same_actor_and_horizon(self):
        for text in (
            "a December cut of 50 basis points",
            "a cut of 50 basis points in December",
            "an ECB rate cut of 50 basis points",
            "a tax cut of 50 basis points",
            "a cut to 3.00 per cent",
            "a cut because output growth could rise by 0.5 percentage points",
            "a cut of 0 percentage points",
            "a cut of 25 basis points or a cut of 50 basis points",
        ):
            with self.subTest(text=text):
                self.assertIn(
                    "alternative",
                    self.findings(f"If demand weakens, {text} is possible."),
                )

    def test_a_rejected_hold_is_distinct_from_two_live_alternatives(self):
        explicit = "If the outlook holds, expect the Riksbank to lower its policy rate rather than leave it unchanged."
        ambiguous = "If the outlook holds, the Riksbank could lower its policy rate or leave it unchanged."
        alternative = (
            "If inflation rebounds, the Riksbank could hold the policy rate unchanged."
        )
        self.assertNotIn("base_case", self.findings(alternative, explicit))
        self.assertIn("base_case", self.findings(alternative, ambiguous))
        self.assertEqual(
            forecasting.main_directions(
                "The policy rate is unlikely to fall rather than stay unchanged."
            ),
            set(),
        )

    def test_equal_hikes_and_unrelated_percentages_are_rejected(self):
        base = "The Riksbank could hike by 0.25 percentage points."
        for prediction, valid in (
            ("It could hike by 50 basis points.", True),
            ("It could hike by 25 basis points.", False),
            (
                "It could hike because inflation could rise by 0.50 percentage points.",
                False,
            ),
        ):
            with self.subTest(prediction=prediction):
                self.assertEqual(
                    "alternative" not in self.findings(prediction, base), valid
                )

    def test_aliases_refer_to_the_same_policy_actor(self):
        self.assertTrue(
            forecasting.distinct_path(
                "The Federal Reserve could cut by 25 bp.",
                "The FOMC could cut by 50 bp.",
                "lower",
                "What direction will the Fed choose for its policy rate?",
            )
        )
