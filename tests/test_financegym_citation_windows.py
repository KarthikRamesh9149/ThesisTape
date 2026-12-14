"""Synthetic controls for exact archived prose, independent of any benchmark outcome."""

import unittest

from evaluations.financegym_v2 import citation_windows as windows
from evaluations.financegym_v2 import workflow as w


class ChangeWindows(unittest.TestCase):
    month = "What do the November 2021 figures show?"
    source = (
        "In trend terms, in November 2021, monthly orders recorded in all regions "
        "increased by 1.3 million orders (0.6%) to 231 million orders."
    )
    left = "Separately, November trend orders across all regions rose by {{P3|1.3 million orders}} ("
    right = ") to {{P3|231 million orders}}, a sign of continued activity."
    first = "digital sales values, fell by 1.4% during November 2021"
    second = "As total sales showed a greater fall during the month (3.5%)"
    comparison = first + ", and by 1.1% over the year. " + second + ", the share rose."
    online = "Digital sales fell {{P3|1.4%}} in November versus a "
    total = " fall in total sales, so the share rose."

    def accepts(self, *, comparison=False, **changes):
        s, quotes, left, right, literal = (
            (
                self.comparison,
                [self.first, self.second],
                self.online,
                self.total,
                "3.5%",
            )
            if comparison
            else (self.source, [self.source], self.left, self.right, "0.6%")
        )
        params = {
            "pid": "P3",
            "literal": literal,
            "source": s,
            "quotes": quotes,
            "before": left,
            "after": right,
            "question": self.month,
        }
        return windows.interpreted_change(**(params | changes))

    def test_both_movements_belong_to_one_observation(self):
        self.assertTrue(self.accepts())
        self.assertTrue(
            self.accepts(before=self.left.replace(" across all regions", ""))
        )
        for changes in (
            {"before": self.left.replace("rose", "fell")},
            {"before": self.left.replace("November", "October")},
            {"before": self.left.replace("trend", "seasonally adjusted")},
            {"before": self.left.replace("orders across", "sales across")},
            {"before": self.left.replace("all regions", "all countries")},
            {"before": self.left.replace("Separately", "If fulfilled")},
            {"before": self.left.replace("1.3", "1.2")},
            {"before": self.left.replace("P3", "P1")},
            {"literal": "0.5%"},
            {"after": self.right.replace("231", "230")},
            {"after": self.right.replace("orders", "sales")},
            {"after": self.right.replace("million", "billion")},
            {"after": self.right.replace("P3", "P1")},
            {"question": self.month.replace("2021", "2020")},
            {"question": self.month + " Compare November 2020."},
            {"quotes": [self.source.split(" to ")[0]]},
            {"source": self.source + " " + self.source},
            {"source": "Prior loss (0.6%). " + self.source},
        ):
            with self.subTest(changes=changes):
                self.assertFalse(self.accepts(**changes))

    def test_monthly_comparison_requires_both_exact_adjacent_windows(self):
        self.assertTrue(self.accepts(comparison=True))
        for changes in (
            {"literal": "3.6%"},
            {"quotes": [self.first]},
            {"quotes": [self.second]},
            {"quotes": [self.first, self.second.lower()]},
            {"before": self.online.replace("Digital", "Overseas")},
            {"before": self.online.replace("fell", "rose")},
            {"before": self.online.replace("November", "December")},
            {"before": self.online.replace("P3", "P4")},
            {"before": self.online.replace("1.4", "3.4")},
            {"after": self.total.replace("sales", "revenue")},
            {"after": self.total.replace("fall", "rise")},
            {"source": "Not " + self.comparison},
            {"source": self.comparison.replace(". As", ". In July. As")},
            {"source": self.comparison + " " + self.comparison},
            {"question": self.month.replace("2021", "2022")},
        ):
            with self.subTest(changes=changes):
                self.assertFalse(self.accepts(comparison=True, **changes))
        reduced = self.comparison.replace("3.5%", "0.2%")
        self.assertFalse(
            self.accepts(
                comparison=True,
                source=reduced,
                literal="0.2%",
                quotes=[self.first, self.second.replace("3.5%", "0.2%")],
            )
        )

    def test_unit_and_reference_integrity_through_compiler(self):
        claim = w.Claim(
            mode="interpretation",
            text=self.left + "{{P3|0.6%}}" + self.right,
            citations=[w.core.Ref(passage="P3", quote=self.source)],
        )
        p = {
            "text": self.source,
            "url": "https://example.org/archive",
            "locator": "original",
            "proof": {"locator": "original"},
        }
        task = w.Task(self.month, "2021-12-30")
        got = w.compile_claim(claim, task, {"P3": p}, {})
        self.assertIn("1.3 million orders (0.6%) to 231 million orders", got["text"])
        self.assertEqual(got["citations"], [claim.citations[0].model_dump()])
        for term in ("0.7%", "-0.6%", "0.6", "0.6 percentage points"):
            with (
                self.subTest(term=term),
                self.assertRaises((ValueError, w.core.CaseError)),
            ):
                w.compile_claim(
                    claim.model_copy(update={"text": claim.text.replace("0.6%", term)}),
                    task,
                    {"P3": p},
                    {},
                )
        with self.assertRaises((ValueError, w.core.CaseError)):
            w.compile_claim(
                claim,
                task,
                {"P3": {**p, "text": "Other figures.", "title": self.source}},
                {},
            )
