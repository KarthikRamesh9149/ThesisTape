"""An inferred date may never become a fact by using a question marker."""

import unittest

from evaluations.financegym_v2 import workflow as w


class HorizonBindingTests(unittest.TestCase):
    question = "At the fiscal second quarter 2024 results, how could sales change next quarter?"
    meeting = "Why did the board make its June 2024 policy decision?"
    source = "The committee reduced its target after a slowdown in activity."

    def render(self, text, question=None, mode="interpretation", **updates):
        claim = w.Claim(
            mode=mode,
            text=text,
            citations=[w.core.Ref(passage="P1", quote=self.source)],
        )
        passage = {
            "title": "June 2024 policy assessment",
            "url": "https://example.org/report",
            "text": self.source,
            "available": "2024-06-13",
            **updates,
        }
        return w.compile_claim(
            claim, w.Task(question or self.question, "2024-09-23"), {"P1": passage}, {}
        )["text"]

    def test_exact_question_meeting_is_an_outlook_horizon_only(self):
        question = "How likely is another cut at the July meeting?"
        line = "A hold at the {{Q|July meeting}} is more likely than another cut."
        self.assertEqual(
            self.render(line, question),
            "A hold at the July meeting is more likely than another cut.",
        )
        self.assertEqual(
            self.render("Rates could rise at the {{Q|July meeting}}.", question),
            "Rates could rise at the July meeting.",
        )
        for revised, q, mode in (
            (line.replace("July", "June"), question, "interpretation"),
            (line, question.replace("July meeting", "July meetings"), "interpretation"),
            (line, question, "fact"),
            (line.replace("}}", "}} percent"), question, "interpretation"),
            (line.replace("}}", "}} on 17 July"), question, "interpretation"),
            (
                line.replace("July meeting", "July 2024 meeting"),
                question,
                "interpretation",
            ),
            (
                "The committee cut rates at the {{Q|July meeting}}.",
                question,
                "interpretation",
            ),
        ):
            with (
                self.subTest(revised=revised, q=q, mode=mode),
                self.assertRaises(ValueError),
            ):
                self.render(revised, q, mode)

    def test_exact_named_period_remains_verbatim(self):
        self.assertEqual(
            self.render(
                "In {{Q|fiscal second quarter 2024}}, activity slowed.", mode="fact"
            ),
            "In fiscal second quarter 2024, activity slowed.",
        )

    def test_period_article_must_appear_as_asked(self):
        question = "Will bookings improve in the fourth quarter versus the third?"
        statement = "Assess the change in {{Q|the fourth quarter}}."
        self.assertEqual(
            self.render(statement, question), "Assess the change in the fourth quarter."
        )
        for bad in (
            "the first quarter",
            "the fourth quarter 2024",
            "the fiscal fourth quarter",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.render(statement.replace("the fourth quarter", bad), question)

    def test_issuer_quarter_with_year_after_the_quarter_word(self):
        question = "At the March quarter 2024 results, what changed in activity?"
        label = "In {{Q|March quarter 2024}}, activity slowed."
        self.assertEqual(
            self.render(label, question, mode="fact"),
            "In March quarter 2024, activity slowed.",
        )
        for edited in (
            label.replace("March", "April"),
            label.replace("2024", "2023"),
            label.replace("March quarter 2024", "March 31, 2024"),
            label.replace("March quarter 2024", "March 2024 quarter"),
            label.replace("}},", "}} million,"),
        ):
            with self.subTest(edited=edited), self.assertRaises(ValueError):
                self.render(edited, question, mode="fact")

    def test_forecast_uses_only_the_requested_relative_horizon(self):
        for mode, text in (
            ("interpretation", "In {{Q|fiscal Q3 2024}}, shipments should rise."),
            (
                "conditional",
                "If orders rebound, sales could rise in {{Q|fiscal Q3 2024}}.",
            ),
            (
                "fact",
                "The forecast covers {{Q|fiscal Q3 2024}}, the quarter after the results.",
            ),
        ):
            with self.subTest(mode=mode):
                self.assertEqual(
                    self.render(text, mode=mode),
                    text.replace("{{Q|fiscal Q3 2024}}", "the next quarter"),
                )
        self.assertEqual(
            self.render(
                "The call is for {{Q|calendar Q1 2025}}.",
                "At calendar Q4 2024 results, what is the outlook for next quarter?",
            ),
            "The call is for the next quarter.",
        )

    def test_wrong_or_ambiguous_quarters_amounts_and_facts_still_fail(self):
        for q, marker, mode, template in (
            (
                self.question,
                "calendar Q3 2024",
                "conditional",
                "If orders grow in @, profit could rise.",
            ),
            (
                self.question,
                "fiscal Q4 2024",
                "interpretation",
                "Orders should grow in @.",
            ),
            (
                self.question,
                "fiscal Q3 2023",
                "interpretation",
                "Orders should grow in @.",
            ),
            (self.question, "fiscal Q3 2024", "fact", "Sales grew in @."),
            (
                self.question,
                "fiscal Q3 2024",
                "interpretation",
                "Orders should grow in @ million.",
            ),
            (self.question, "fiscal Q3 2024", "interpretation", "The target is USD @."),
            (
                "From fiscal Q1 2024 to fiscal Q2 2024, what about next quarter?",
                "fiscal Q3 2024",
                "interpretation",
                "Sales might rise in @.",
            ),
            (
                "How did fiscal Q2 2024 end?",
                "fiscal Q3 2024",
                "interpretation",
                "Sales might rise in @.",
            ),
            (
                "How did fiscal Q4 2024 end and what about next quarter?",
                "fiscal Q1 2024",
                "interpretation",
                "Sales might rise in @.",
            ),
        ):
            with (
                self.subTest(marker=marker, template=template),
                self.assertRaises(ValueError),
            ):
                self.render(template.replace("@", "{{Q|" + marker + "}}"), q, mode)

    def test_period_is_an_adjective_only_in_a_projection(self):
        self.assertEqual(
            self.render(
                "If orders recover, that should lift {{Q|fiscal Q3 2024}} sales.",
                mode="conditional",
            ),
            "If orders recover, that should lift next-quarter sales.",
        )
        for text in (
            "We reported {{Q|fiscal Q3 2024}} sales and should raise guidance.",
            "The company should pay {{Q|fiscal Q3 2024}} million.",
            "Orders should lift {{Q|fiscal Q3 2024}} sales by {{Q|99%}}.",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.render(text)

    def test_effect_on_a_group_does_not_ask_for_a_specific_day(self):
        self.assertEqual(
            self.render(
                "On {{Q|13 June 2024}}, the committee cut its target.",
                self.meeting + " Trace the effect on borrowers.",
                "fact",
            ),
            "In June 2024, the committee cut its target.",
        )

    def test_remove_unverified_day_instead_of_using_capture_date_as_event_date(self):
        for raw, expected in (
            (
                "On {{Q|13 June 2024}}, the committee cut its target.",
                "In June 2024, the committee cut its target.",
            ),
            (
                "At the {{Q|13 June 2024}} decision, the target fell.",
                "At the June 2024 decision, the target fell.",
            ),
        ):
            self.assertEqual(self.render(raw, self.meeting, "fact"), expected)

    def test_day_is_not_forgiven_on_conflicts_deadlines_or_missing_support(self):
        raw = "On {{Q|13 June 2024}}, the committee cut its target."
        for text, q, extra in (
            (raw, self.meeting, {"available": "2024-06-14"}),
            (raw, self.meeting, {"title": "Policy statement"}),
            (raw.replace("13 June", "31 June"), self.meeting, {}),
            (raw.replace("June", "July"), self.meeting, {}),
            (raw.replace("On", "By"), self.meeting, {}),
            (raw.replace("On", "As of"), self.meeting, {}),
            (raw, "On which day did the board make its June 2024 policy decision?", {}),
            (raw, "Why did the board make its 11 June 2024 policy decision?", {}),
            (
                raw,
                "Why did the board make its June 2024 and July 2024 policy decisions?",
                {},
            ),
            (raw, self.meeting, {"available": "2024-10-13"}),
        ):
            with (
                self.subTest(text=text, q=q, extra=extra),
                self.assertRaises(ValueError),
            ):
                self.render(text, q, "fact", **extra)
