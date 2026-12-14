"""Financial values must retain their own direction, period and measure."""

import re
import unittest

from evaluations.financegym_v2 import change_binding, stats_nz
from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evaluator import paired_development as paired
from evaluations.financegym_v2.evidence import Passage
from evaluations.financegym_v2.quality_account import pinned


class ReportedChanges(unittest.TestCase):
    task = w.Task("What happened to growth and orders?", "2024-06-01")

    @staticmethod
    def source(text):
        url = "https://example.org/report"
        return Passage(
            "Results", url, url, "Issuer", "2024-05-30", "wayback", "Results", text
        )

    def check(self, text, source, *, quote=None, mode="fact"):
        p = self.source(source) if isinstance(source, str) else source
        claim = w.Claim(
            mode=mode,
            text=text,
            citations=[w.core.Ref(passage="P1", quote=quote or p.text[:240])],
        )
        return w.compile_claim(claim, self.task, {"P1": p.public()}, {})

    def test_parenthetical_magnitude_requires_same_movement_and_full_quote(self):
        s = "In trend terms, monthly hours worked increased by 5.7 million hours (0.3%) in April."
        text = "Trend hours rose by {{P1|5.7 million hours}} ({{P1|0.3%}}) in April."
        self.assertEqual(
            self.check(text, s)["text"],
            "Trend hours rose by 5.7 million hours (0.3%) in April.",
        )
        for wrong, source in [
            (text.replace("rose", "fell"), s),
            (text, s.replace("increased", "did not increase")),
            (text, s.replace("increased by", "|")),
            (text, s + " Loss (0.3%)"),
            (text.replace("rose", "never rose"), s),
            (text, s.replace("increased", "decreased")),
            (text.replace("5.7", "5.1"), s),
            (text.replace("April", "March"), s),
            (text.replace("Trend", "Seasonally adjusted"), s),
            (text.replace("Trend", "Unadjusted"), s),
        ]:
            with (
                self.subTest(wrong=wrong, source=source),
                self.assertRaises(ValueError),
            ):
                self.check(wrong, source)
        with self.assertRaises(ValueError):
            self.check(text, s, quote="5.7 million hours (0.3%)")

    def test_reported_monthly_fall_requires_same_metric_and_direction(self):
        s = "Online spending fell by 1.4%. As total spend showed a greater fall during the month (2.3%), online share rose."
        text = "Online spending fell {{P1|1.4%}} month on month, less than the {{P1|2.3%}} fall in total spending."
        self.assertIn("2.3% fall", self.check(text, s)["text"])
        for wrong in (
            text.replace(" fall", " increase"),
            text.replace("total spending", "total imports"),
            text.replace("month on month", "year over year"),
            text.replace("the {{P1|2.3%}}", "not the {{P1|2.3%}}"),
        ):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                self.check(wrong, s)
        with self.assertRaises(ValueError):
            self.check(
                text,
                s.replace(
                    "As total spend showed a greater fall during the month",
                    "Net losses",
                ),
            )

    def test_change_noun_adjacent_to_figure_overrides_unrelated_verb(self):
        source = "Unit costs decreased 9% on a 17% increase in capacity."
        supported = "Capacity, measured in units offered, rose {{P1|17%}}."
        self.assertIn("rose 17%", self.check(supported, source)["text"])
        for wrong in (
            "Capacity fell {{P1|17%}}.",
            "Unit costs rose {{P1|17%}}.",
            "Unit costs rose {{P1|9%}}.",
        ):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                self.check(wrong, source)
        inverse = "Unit costs rose 9% on a 17% decrease in shipments."
        self.assertIn(
            "fell 17%", self.check("Shipments fell {{P1|17%}}.", inverse)["text"]
        )
        with self.assertRaises(ValueError):
            self.check("Shipments rose {{P1|17%}}.", inverse)

    def test_parenthetical_currency_basis_requires_explicit_growth(self):
        source = "Total revenue was up 12% (13.5% ex-FX) year over year."
        claim = "Revenue rose {{P1|12%}} as reported versus {{P1|13.5% ex-FX}}."
        self.assertEqual(
            self.check(claim, source)["text"],
            "Revenue rose 12% as reported versus 13.5% ex-FX.",
        )
        for text in (
            source.replace("up", "down"),
            source.replace("up", "not up"),
            source.replace("13.5", "-13.5"),
            source.replace("ex-FX", "reported"),
            "Revenue | 12% | (13.5% ex-FX) | quarterly",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.check(claim, text)
        with self.assertRaises(ValueError):
            self.check(claim, source, quote="12% (13.5% ex-FX)")
        with self.assertRaises(ValueError):
            self.check(claim.replace("rose", "fell"), source)

    def test_mixed_direction_and_comparison_window(self):
        s = "Sales rose 13% year over year, while orders fell 3% from the previous quarter."
        answer = "Sales climbed {{P1|13%}} YoY, while orders declined {{P1|3%}} quarter over quarter."
        self.assertIn("orders declined 3%", self.check(answer, s)["text"])
        for bad in (
            answer.replace("climbed", "fell"),
            answer.replace("declined", "grew"),
            answer.replace("YoY", "QoQ"),
            answer.replace("quarter over quarter", "year-on-year"),
        ):
            with (
                self.subTest(text=bad),
                self.assertRaises(change_binding.ChangeConflict),
            ):
                self.check(bad, s)

    def test_recover_context_only_at_the_matching_span(self):
        s = "Product revenue rose 11% from a year ago. Service revenue fell 11% quarter over quarter."
        self.check("Service revenue fell {{P1|11%}} QoQ.", s, quote="fell 11%")
        self.check("Product revenue grew {{P1|11%}} YoY.", s)
        self.check("Service revenue fell {{P1|11%}} QoQ.", s)
        for bad in (
            "Service revenue rose {{P1|11%}} QoQ.",
            "Product revenue grew {{P1|11%}} quarter over quarter.",
            "Product revenue declined {{P1|11%}} year over year.",
        ):
            with (
                self.subTest(text=bad),
                self.assertRaises(change_binding.ChangeConflict),
            ):
                self.check(bad, s)
        with self.assertRaises(change_binding.ChangeConflict):
            self.check("Service revenue rose {{P1|11%}}.", s, quote="rose 11%")
        with self.assertRaisesRegex(ValueError, "Witness quote"):
            self.check("Product revenue grew {{P1|11%}}.", s, quote="Surged 11%")

    def test_short_literals_cannot_use_the_end_of_another_number(self):
        for other in ("18%", "18.8%", "0.8%", "7,008%", "-8%"):
            source = f"Sales rose {other}, while costs declined 8%."
            with (
                self.subTest(other=other),
                self.assertRaises(change_binding.ChangeConflict),
            ):
                self.check("Costs rose {{P1|8%}}.", source)

    def test_policy_move_and_level_are_different(self):
        src = "The expected 50 basis point cut took the policy rate to 4.25%."
        self.check(
            "The bank lowered the policy rate by {{P1|50 basis point}}s to {{P1|4.25%}}.",
            src,
        )
        for bad in (
            "The bank raised rates by {{P1|50 basis point}}s to {{P1|4.25%}}.",
            "The bank announced a {{P1|50}} basis point increase to {{P1|4.25%}}.",
        ):
            with (
                self.subTest(bad=bad),
                self.assertRaises(change_binding.ChangeConflict),
            ):
                self.check(bad, src)
        self.check("The policy rate was {{P1|4.25%}} after a reduction.", src)

    def test_figure_is_attached_to_its_own_series(self):
        for name, other in (
            ("Public payrolls", "Private payrolls"),
            ("Gross margin", "Operating margin"),
            ("Product revenue", "Service revenue"),
            ("Sales values", "Sales volumes"),
        ):
            source = f"{name} rose 5% and {other} rose 2%."
            good = f"{name} rose " + "{{P1|5%}}, as " + other + " rose {{P1|2%}}."
            with self.subTest(series=name):
                self.check(good, source)
                with self.assertRaises(change_binding.ChangeConflict):
                    self.check(good.replace("5%", "2%"), source, mode="interpretation")

    def test_quarterly_report_is_not_a_quarterly_growth_rate(self):
        s = "Quarterly revenue increased 12% year on year."
        self.check("Quarterly revenue rose {{P1|12%}} year over year.", s)
        self.check("Revenue grew {{P1|12%}}. Orders declined.", s)
        self.check(
            "If sales fell {{P1|12%}}, cash conversion could weaken.",
            s,
            mode="conditional",
        )
        self.check(
            "Income growth slowed to {{P1|12%}}.",
            "Income growth slowed to 12% from a year ago.",
        )

    def test_two_equal_numbers_require_one_coherent_source_occurrence(self):
        for first, second in (
            ("Public payrolls", "Private payrolls"),
            ("Gross margin", "Operating margin"),
            ("Product revenue", "Service revenue"),
            ("Sales values", "Sales volumes"),
        ):
            for a, b in (("YoY", "QoQ"), ("QoQ", "MoM"), ("MoM", "YoY")):
                for amount in ("2.8%", "9.1%"):
                    source = f"{first} increased {amount} {a} and {second} declined {amount} {b}."
                    number = "{{P1|" + amount + "}}"
                    correct = (
                        f"{second} fell {number} {b}, while {first} grew {number} {a}."
                    )
                    with self.subTest(series=first, period=a, value=amount):
                        self.check(correct, source)
                        for wrong in (
                            correct.replace("fell", "rose"),
                            correct.replace(first, second),
                            correct.replace(a, b),
                        ):
                            with self.assertRaises(change_binding.ChangeConflict):
                                self.check(wrong, source)

    def test_decline_language_can_bind_a_printed_negative_only_in_its_own_row(self):
        for row in pinned(paired.ROOT / "official-workbooks.json", paired.SOURCES):
            if row["proof"]["series"] != stats_nz.RETAIL:
                continue
            p = Passage(**row["passage"])
            amount, other = re.findall(r"-?\d+\.\d+%", p.text)
            self.assertTrue(amount.startswith("-"))
            quote = "Retail sales volumes " + amount + "."
            unsigned = amount.removeprefix("-")
            text = "Retail sales volumes fell by {{P1|" + unsigned + "}}."
            with self.subTest(period=p.available):
                for correct in (
                    text,
                    text.replace(unsigned, amount),
                    text.replace("fell by", "declined"),
                ):
                    compiled = self.check(correct, p, quote=quote)
                    self.assertEqual(
                        compiled["text"],
                        "Retail sales volumes changed by " + amount + ".",
                    )
                    self.assertEqual(compiled["citations"][0]["quote"], quote)
                for wrong in (
                    text.replace("fell by", "rose by"),
                    text.replace("fell by", "did not decline by"),
                    text.replace("fell by", "were"),
                    text.replace("volumes", "values"),
                    text.replace(unsigned, "+" + unsigned),
                    text.replace(unsigned, other.removeprefix("-")),
                    text.replace("fell by", "fell year over year by"),
                ):
                    with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                        self.check(wrong, p, quote=quote)
                with self.assertRaises(ValueError):
                    self.check(
                        text, p, quote="Percentage change from previous quarter."
                    )
                with self.assertRaises(ValueError):
                    self.check(text, self.source(quote))

    def test_saved_statistical_extracts_keep_basis_and_series(self):
        for row in pinned(paired.ROOT / "official-workbooks.json", paired.SOURCES):
            p = Passage(**row["passage"])
            with self.subTest(date=p.available, table=p.title):
                a, b = re.findall(r"-?\d+\.\d+%", p.text)
                if row["proof"]["series"] == stats_nz.CPI:
                    self.check(
                        "CPI grew {{P1|" + a + "}} QoQ and {{P1|" + b + "}} YoY.", p
                    )
                    for bad in (
                        "Quarterly CPI rose {{P1|" + b + "}}.",
                        "CPI fell {{P1|" + a + "}} from the previous quarter.",
                    ):
                        with self.assertRaises(change_binding.ChangeConflict):
                            self.check(bad, p)
                else:
                    self.check("Retail sales volumes changed by {{P1|" + a + "}}.", p)
                    for bad in (
                        "Sales values changed by {{P1|" + a + "}}.",
                        "Retail sales volumes rose {{P1|" + a + "}}.",
                        "Sales values changed by {{P1|" + b + "}} year over year.",
                    ):
                        with self.assertRaises(change_binding.ChangeConflict):
                            self.check(bad, p)

    def test_review_cannot_override_an_inverted_claim_or_delete_a_valid_sibling(self):
        p = self.source(
            "Sales rose 12% year over year and orders fell 4% year over year."
        )

        def claim(text):
            return w.Claim(
                mode="fact",
                text=text,
                citations=[w.core.Ref(passage="P1", quote=p.text)],
            )

        good = claim("Sales increased {{P1|12%}} year over year.")
        bad = claim("Orders increased {{P1|4%}} year over year.")
        draft = w.Draft(answers=[w.Answer(need="R1", claims=[good, bad])], outlook=None)
        needs = {"R1": object()}
        memo, blocks, issues = w.assemble(self.task, needs, draft, {"P1": p}, {})
        self.assertNotIn("Orders increased", memo)
        self.assertIn("Sales increased 12%", memo)
        self.assertIn("Direction", issues["R1"][0])
        direct = w.Verdict(
            item="R1",
            grade="direct",
            witness=blocks["R1"][0]["text"],
            reason="Supported",
        )
        review = w.Review(
            checks=[direct], missed_question_parts=[], unsupported_claims=[]
        )
        self.assertIn("R1", w.assess(memo, blocks, issues, needs, review))
        draft.answers[0].claims[1] = claim("Orders fell {{P1|4%}} year over year.")
        _, fixed, remaining = w.assemble(self.task, needs, draft, {"P1": p}, {})
        self.assertNotIn("R1", remaining)
        self.assertEqual(fixed["R1"][0], blocks["R1"][0])
        self.assertEqual(len(fixed["R1"]), 2)
