"""Exercise the same claim compiler used for live reports."""

import unittest

from evaluations.financegym_v2 import workflow as w
from scripts.disney_hulu_case import CaseError


class QuestionPeriods(unittest.TestCase):
    source = "Management discussed quarterly retail performance."
    question = "What changed between fiscal Q2 2024 and fiscal Q3 2024?"

    def render(self, text, question=None, mode="fact", source=None):
        quote = self.source if source is None else source
        claim = w.Claim(
            text=text, mode=mode, citations=[w.core.Ref(passage="P1", quote=quote)]
        )
        return w.compile_claim(
            claim,
            w.Task(question or self.question, "2024-12-14"),
            {"P1": {"url": "https://example.org/report", "text": quote}},
            {},
        )["text"]

    def test_period_markers_preserve_exact_question_wording(self):
        for label in (
            "fiscal Q2 2024",
            "fiscal Q3 2024",
            "calendar Q1 2024",
            "Q2 FY2024",
            "first half of 2024",
            "second-quarter 2024",
            "June 2024 quarter",
            "calendar H2 2024",
            "the third fiscal quarter of 2024",
        ):
            with self.subTest(label=label):
                question = f"What happened during {label}?"
                self.assertEqual(
                    self.render(
                        "Retail activity changed during {{Q|" + label + "}}.", question
                    ),
                    "Retail activity changed during " + label + ".",
                )

    def test_absent_altered_or_malformed_period_rejected(self):
        for question, marker in (
            (self.question, "fiscal Q4 2024"),
            (self.question, "calendar Q2 2024"),
            (self.question, "fiscal Q2 2023"),
            (self.question, "June 2024 quarter"),
            (self.question, "second-quarter 2024"),
            ("What happened in nonfiscal Q2 2024?", "fiscal Q2 2024"),
            ("What happened in fiscal Q2 20240?", "fiscal Q2 2024"),
            ("Explain the third half of 2024.", "third half of 2024"),
            ("Explain H4 2024.", "H4 2024"),
        ):
            with (
                self.subTest(question=question, marker=marker),
                self.assertRaises((CaseError, ValueError)),
            ):
                self.render(
                    "Retail activity changed during {{Q|" + marker + "}}.", question
                )
        with self.assertRaisesRegex(ValueError, "qualifier"):
            self.render("Retail activity changed in calendar {{Q|Q2 2024}}.")

    def test_year_cannot_establish_a_financial_fact_or_a_conditional_amount(self):
        for amount in (
            "USD {{Q|2024}} million",
            "${{Q|2024}}",
            "{{Q|2024}}%",
            "{{Q|2024}} per cent",
            "{{Q|2024}} pct.",
            "{{Q|2024}}bn",
            "{{Q|2024}} basis points",
            "{{Q|2024}} percentage points",
            "${{Q|fiscal Q2 2024}} million",
        ):
            for mode in ("fact", "conditional"):
                with (
                    self.subTest(amount=amount, mode=mode),
                    self.assertRaises((CaseError, ValueError)),
                ):
                    self.render(
                        f"If revenue reaches {amount}, growth could slow.",
                        mode=mode,
                        source="In 2024, management discussed retail performance.",
                    )

    def test_conditional_unit_and_scale_are_bound_at_one_question_occurrence(self):
        q = "If costs reach USD 2024 million and returns rise 2%, what happens?"
        year_source = "In 2024, management discussed retail performance."
        correct = "If costs reach USD {{Q|2024}} million, growth could slow."
        self.assertEqual(
            self.render(correct, q, "conditional", year_source),
            "If costs reach USD 2024 million, growth could slow.",
        )
        self.assertEqual(
            self.render(
                correct, q.replace("2024 million", "2024mn"), "conditional", year_source
            ),
            "If costs reach USD 2024 million, growth could slow.",
        )
        self.assertEqual(
            self.render(
                "If returns rise {{Q|2}}%, growth could slow.", q, "conditional"
            ),
            "If returns rise 2%, growth could slow.",
        )
        for amount in (
            "USD {{Q|2024}} billion",
            "USD {{Q|2024}}",
            "{{Q|2024}}%",
            "CAD {{Q|2024}} million",
            "{{Q|2}} percentage points",
            "-USD {{Q|2024}} million",
            "{{Q|2}} basis points",
        ):
            with (
                self.subTest(amount=amount),
                self.assertRaises((CaseError, ValueError)),
            ):
                self.render(
                    f"If costs reach {amount}, growth could slow.",
                    q,
                    "conditional",
                    year_source,
                )
        with self.assertRaises(ValueError):
            self.render(correct, q, "fact", year_source)
        with self.assertRaises(ValueError):
            self.render(
                correct, q.replace("USD 2024", "-USD 2024"), "conditional", year_source
            )

    def test_an_original_financial_witness_can_support_the_fact(self):
        source = "Retail revenue was USD 2024 million in the quarter."
        for ident in ("Q", "P1"):
            self.assertEqual(
                self.render(
                    "Retail revenue was USD {{" + ident + "|2024}} million.",
                    source=source,
                ),
                "Retail revenue was USD 2024 million.",
            )


class DatedEvent(unittest.TestCase):
    def render(
        self,
        label,
        *,
        quotation="The board met on Thursday (18 July), with members reassessing forecasts.",
        date="2024-07-20",
        prefix="On ",
        suffix=", the board reassessed forecasts.",
    ):
        row = {
            "text": quotation,
            "available": date,
            "url": "https://example.org/decision",
        }
        claim = w.Claim(
            mode="fact",
            text=prefix + "{{P1|" + label + "}}" + suffix,
            citations=[w.core.Ref(passage="P1", quote=quotation)],
        )
        return w.compile_claim(
            claim, w.Task("What did the board do?", "2024-08-13"), {"P1": row}, {}
        )

    def test_date_requires_its_printed_weekday_and_month(self):
        got = self.render("18 July")
        self.assertEqual(
            got["text"], "On Thursday (18 July), the board reassessed forecasts."
        )
        self.assertEqual(got["pids"], ["P1"])

    def test_changed_or_unsupported_date_and_amount_fail(self):
        for changes in (
            {"label": "19 July"},
            {"date": "2024-07-17"},
            {"date": "2024-08-15"},
            {
                "quotation": "The board met on Wednesday (18 July), with members reassessing forecasts."
            },
            {"quotation": "Bookings fell to (18 July), below expectations."},
            {"prefix": "USD "},
            {"suffix": " million."},
            {"label": "18", "quotation": "The loss was (18)."},
        ):
            with self.subTest(case=changes), self.assertRaises((CaseError, ValueError)):
                self.render(**{"label": "18 July", **changes})

    def test_deadline_requires_exact_preposition_and_year(self):
        task = w.Task("Will approval arrive before the end of 2024?", "2024-02-23")
        quote = "The company expects a decision this year."

        def render(value):
            claim = w.Claim(
                mode="conditional",
                text="If management is right, approval could arrive {{Q|"
                + value
                + "}}.",
                citations=[w.core.Ref(passage="P1", quote=quote)],
            )
            return w.compile_claim(
                claim, task, {"P1": {"url": "https://example.org/a", "text": quote}}, {}
            )

        self.assertIn(
            "before the end of 2024", render("before the end of 2024")["text"]
        )
        for word in (
            "after the end of 2024",
            "before the end of 2023",
            "before the end of 2024 million",
        ):
            with self.assertRaises((CaseError, ValueError)):
                render(word)
