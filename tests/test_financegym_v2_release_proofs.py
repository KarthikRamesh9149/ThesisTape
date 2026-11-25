"""Verify source and release proofs from the normal report compiler."""

import unittest

from evaluations.financegym_v2 import forecasting
from evaluations.financegym_v2 import workflow as w


class ReleaseProofs(unittest.TestCase):
    def test_visible_quotation_spans_only_consecutive_complete_claim_boundaries(self):
        a, b, c = (
            "Sales rose by 7 percent in March.",
            "Costs rose more slowly than sales.",
            "Margins therefore expanded in March.",
        )
        link = " [P1, p. 1](<https://example.org/report#page=1>)"
        blocks = [
            {"text": text, "line_number": index * 2, "rendered": text + link}
            for index, text in enumerate((a, b, c))
        ]
        lines = [a + link, "", b + link, "", c + link]
        for sep in ("\n", "\n\n"):
            self.assertTrue(w.witnessed(a + sep + b, blocks, lines))
        for wrong in (
            b + "\n" + a,
            a + "\n" + c,
            a.replace("7", "8") + "\n" + b,
            a.rstrip(".") + "\n" + b,
            b + "\n" + c.replace("expanded", "fell"),
        ):
            self.assertFalse(w.witnessed(wrong, blocks, lines))
        self.assertFalse(w.witnessed(a + "\n" + b, [blocks[0], blocks[2]], lines))
        self.assertFalse(
            w.witnessed(a + "\n" + b, blocks, [a + link, "", b, "", c + link])
        )
        self.assertFalse(
            w.witnessed(
                a + "\n" + b,
                blocks,
                [a + link, "", b + link.replace("p. 1", "p. 2"), "", c + link],
            )
        )
        self.assertFalse(
            w.witnessed(a + "\n" + b, blocks, [a + link, b + link, "", c + link])
        )

    @staticmethod
    def page(text, edition="https://issuer.example/july.pdf", page=1):
        return {
            "edition": edition,
            "url": f"{edition}#page={page}",
            "locator": f"p. {page}",
            "available": "2024-07-01",
            "text": text,
        }

    def check(self, text, refs, pages, calc=None):
        c = w.Claim(
            mode="fact",
            text=text,
            citations=[{"passage": pid, "quote": quote} for pid, quote in refs],
        )
        return w.compile_claim(
            c, w.Task("Explain the quarter's result.", "2024-07-01"), pages, calc or {}
        )

    def test_first_cash_column_recovers_only_a_uniquely_corroborated_dated_metric(self):
        header = "($ in millions except per share and unit costs)"
        original = (
            "June Quarter 2024 Results. GAAP $ Change % Change "
            + header
            + " Operating revenue 7,655 7,413 242 3.3 % Adjusted $ Change % Change "
            + header
            + " Operating revenue 7,509 7,300 209 2.9 %"
        )
        rec = "Three Months Ended (in millions) June 30, 2024 Operating revenue $ 7,655 Operating revenue, adjusted $ 7,509"
        pages = {"P1": self.page(original), "P2": self.page(rec, page=4)}
        refs = [
            ("P1", header),
            ("P1", "Operating revenue 7,655 7,413 242 3.3 %"),
            ("P2", rec),
        ]
        text = "Operating revenue was {{P1|7,655}} million dollars before adjustments and {{P1|7,509}} million dollars after adjustments."
        out = self.check(text, refs, pages)
        self.assertIn(
            {"passage": "P1", "quote": "Operating revenue 7,509"}, out["citations"]
        )
        with self.assertRaises(ValueError):
            self.check(text.replace("million", "billion"), refs, pages)
        for change in (
            rec.replace("June 30", "March 31"),
            rec.replace("adjusted", "GAAP"),
            rec.replace("Operating revenue, adjusted", "Operating income, adjusted"),
            rec.replace("7,509", "7,510"),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check(
                    text,
                    [*refs[:2], ("P2", change)],
                    {**pages, "P2": self.page(change, page=4)},
                )
        for new_source in (
            self.page(rec, edition="https://issuer.example/other.pdf", page=4),
            {**self.page(rec, page=4), "available": "2024-08-01"},
        ):
            with self.assertRaises(ValueError):
                self.check(text, refs, {**pages, "P2": new_source})
        with self.assertRaises(ValueError):
            self.check(
                text,
                refs,
                {
                    **pages,
                    "P1": self.page(original + " Another operating revenue 7,509"),
                },
            )
        per = "Diluted earnings per share 2.70 2.60 0.10"
        with self.assertRaises(ValueError):
            self.check(
                "Earnings were {{P1|2.70}} million dollars per share.",
                [("P1", header), ("P1", per)],
                {"P1": self.page(original + " " + per)},
            )

    def test_chart_binds_last_period_to_complete_cited_series_and_correct_unit(self):
        h = "Chart 1. One-month percent change in the manufactured goods index, seasonally adjusted, February 2024 - May 2024 Percent change"
        s = "0.2 0.1 0.3 0.0"
        text = "Figure axis 0.0 0.5 1.0 " + h + " " + s + " Chart 2. Another index."
        refs = [("P1", h), ("P1", s)]
        pages = {"P1": self.page(text)}
        good = "From April to May, the index changed by {{P1|0.0}} percent."
        self.assertIn("0.0 percent", self.check(good, refs, pages)["text"])
        for bad in (
            good.replace("May", "March"),
            good.replace("May", "May 2023"),
            good.replace("percent", "percentage points"),
            good.replace("0.0", "0.3"),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.check(bad, refs, pages)
        with self.assertRaises(ValueError):
            self.check(good, [("P1", h), ("P1", "0.0 0.5 1.0")], pages)
        with self.assertRaises(ValueError):
            self.check(good, [("P1", h), ("P1", "0.1 0.3 0.0")], pages)
        with self.assertRaises(ValueError):
            self.check(
                good,
                refs,
                {"P1": self.page(text.replace(s + " Chart 2.", s + " 0.4 Chart 2."))},
            )

    def test_change_column_matches_month_pair_dated_heading_and_complete_row(self):
        h = "Table 2 Adjusted figures March 2023 February 2024r March 2024p February to March 2024 March 2023 to March 2024 millions of dollars % change"
        row = "Metal retailers 10,125 11,220 12,345 1.6 3.1"
        pages = {"P1": self.page(h + " " + row)}
        refs = [("P1", h), ("P1", row)]
        text = "From February to March, adjusted sales rose {{P1|1.6}}%."
        self.assertIn("1.6%", self.check(text, refs, pages)["text"])
        for bad in (
            text.replace("1.6", "3.1"),
            text.replace("1.6", "12,345"),
            text.replace("February", "January"),
            text.replace("1.6}}%", "1.6}} percentage points"),
            text.replace("1.6}}%", "1.6}} million dollars"),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.check(bad, refs, pages)
        with self.assertRaises(ValueError):
            self.check(
                text, refs, {"P1": self.page(h + " Table 3 Values by province " + row)}
            )

    def test_direction_as_sign_requires_an_affirmative_call(self):
        q = "What is the direction of the monthly change in sales?"
        self.assertEqual(
            forecasting.main_directions(
                "Positive is the base case for the monthly change in sales if early estimates hold.",
                q,
            ),
            {"higher"},
        )
        self.assertEqual(
            forecasting.main_directions(
                "The change should be negative if shipments disappoint.", q
            ),
            {"lower"},
        )
        self.assertFalse(
            forecasting.main_directions(
                "Sales are uncertain if positive sentiment persists.", q
            )
        )
        self.assertFalse(
            forecasting.main_directions(
                "A positive review accompanied the latest sales report.", q
            )
        )
