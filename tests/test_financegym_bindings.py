"""Corrections to invalid citation markup must not rewrite the author's analysis."""

import json
from unittest import TestCase
from unittest.mock import Mock

from evaluations.financegym_v2 import model_meter
from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evidence import Passage
from scripts.disney_hulu_case import CaseError


class BindingTests(TestCase):
    def setUp(self):
        self.task = w.Task("How did sales change in the reported period?", "2024-01-10")
        self.ev = {
            f"P{i}": Passage(
                "Quarterly update",
                f"https://example.org/{i}",
                f"https://example.org/{i}",
                "Issuer",
                "2024-01-03",
                "publisher_pdf",
                "p. 1",
                "Net sales grew 12 percent in the reported period.",
            )
            for i in [1, 2]
        }
        self.original = w.Claim(
            mode="fact",
            text="Net sales grew 12 percent in the reported period.",
            citations=[w.core.Ref(passage="P1", quote="Net sales grew 12 percent")],
        )
        self.draft = w.Draft(
            answers=[w.Answer(need="R1", claims=[self.original])], outlook=None
        )
        self.fix = {
            "slot": "R1.1",
            "text": "Net sales grew {{P1|12 percent}} in the reported period.",
            "citations": [{"passage": "P1", "quote": "Net sales grew 12 percent"}],
        }

    def apply(self, answer):
        ask = Mock(return_value=answer)
        draft = w.repair_bindings(self.task, self.draft, self.ev, {}, ask)
        ask.assert_called_once()
        stage, request, limit = ask.call_args.args
        self.assertEqual(stage, "lead.memo_repair")
        self.assertEqual(
            request["model"], model_meter.stage_model("lead.memo", "adaptive")
        )
        self.assertLessEqual(limit, 1400)
        self.assertGreater(ask.call_args.kwargs["keep_usd"], 0)
        self.assertEqual(set(json.loads(request["input"])["passages"]), {"P1"})
        return draft

    def test_verified_markup_only_and_no_call_for_clean_draft(self):
        fixed = self.apply(json.dumps({"edits": [self.fix]}))
        self.assertEqual(fixed.answers[0].claims[0].text, self.fix["text"])
        self.assertEqual(self.draft.answers[0].claims[0].text, self.original.text)
        self.assertEqual(w.binding_surface(self.fix["text"]), self.original.text)
        ask = Mock()
        self.assertEqual(fixed, w.repair_bindings(self.task, fixed, self.ev, {}, ask))
        ask.assert_not_called()

    def test_ambiguous_unfunded_truncated_or_modified_returns_original(self):
        for raw in [
            None,
            w.TRUNCATED,
            "{",
            json.dumps({"edits": []}),
            json.dumps({"edits": [self.fix, self.fix]}),
        ]:
            self.assertEqual(self.apply(raw), self.draft)
        for edit in [
            {"slot": "R2.1"},
            {"text": self.fix["text"].replace("12", "21")},
            {"text": self.fix["text"].replace("grew", "fell")},
            {"text": self.fix["text"].replace("P1", "P2")},
            {"citations": [{"passage": "P1", "quote": "unrelated observation"}]},
            {"citations": [{"passage": "P2", "quote": "Net sales grew 12 percent"}]},
            {"text": self.original.text},
        ]:
            with self.subTest(edit=edit):
                self.assertEqual(
                    self.apply(json.dumps({"edits": [{**self.fix, **edit}]})),
                    self.draft,
                )
        with self.assertRaisesRegex(CaseError, "unresolved provider"):
            w.repair_bindings(
                self.task,
                self.draft,
                self.ev,
                {},
                Mock(side_effect=CaseError("unresolved provider")),
            )

    def test_keeps_checked_expressions_and_outlook_siblings(self):
        raw = self.original.model_copy(
            update={"text": "We would expect {{C1}} in sales if volume holds."}
        )
        ask = Mock()
        self.draft.answers[0].claims[0] = raw
        original = self.draft.model_copy(deep=True)
        w.repair_bindings(self.task, self.draft, self.ev, {}, ask)
        ask.assert_not_called()
        self.draft.outlook = w.Outlook(**{k: raw for k in w.FIELDS})
        self.draft.outlook.mechanism = self.original
        output = self.apply(
            json.dumps({"edits": [{**self.fix, "slot": "mechanism.1"}]})
        )
        self.assertEqual(output.answers, original.answers)
        self.assertEqual(output.outlook.base_case, raw)
        self.assertEqual(output.outlook.mechanism.text, self.fix["text"])


class TrafficTests(TestCase):
    def setUp(self):
        self.task = w.Task(
            "How much did average spend offset the drop in transactions at Example Retail last quarter?",
            "2024-08-30",
        )
        self.obs = Passage(
            "Example Retail, Inc. — SEC 10-Q, accession 0001234567-24-000234",
            "https://www.sec.gov/Archives/edgar/data/1234567/000123456724000234/q.htm",
            "https://www.sec.gov/Archives/edgar/data/1234567/000123456724000234/q.htm",
            "Example Retail, Inc.",
            "2024-08-26",
            "sec_filing",
            "Management’s Discussion and Analysis, period ended 2024-08-03",
            "The comparable sales decrease of 3.1% for the 13 weeks ended August 3, 2024 was driven by a 5.0% decrease in transactions and a 2.0% increase in average ticket.",
        )

    def derive(self, **changes):
        return w.reported_changes.derive(
            self.task.question,
            self.task.cutoff,
            {"P1": {**self.obs.public(), **changes}},
        )

    def test_sourced_effect_uses_observed_net_instead_of_ticket_growth(self):
        values = self.derive()
        self.assertEqual(values["C26"]["unit"], "percentage points")
        self.assertEqual(values["C26"]["value"], "1.9")
        self.assertEqual(values["C27"]["unit"], "percent")
        self.assertEqual(float(values["C27"]["value"]), 38)
        self.assertEqual(values["C26"]["signed_terms"], [["P1", self.obs.text]])
        claim = w.Claim(
            mode="interpretation",
            text="The increase in spending offset approximately {{C26}} percentage points of the decline, or about {{C27}}% of the traffic loss.",
            citations=[w.core.Ref(passage="P1", quote=self.obs.text)],
        )
        words = w.compile_claim(
            claim,
            self.task,
            {"P1": {**self.obs.public(), "proof": {"locator": self.obs.locator}}},
            values,
        )["text"]
        self.assertIn("1.9", words)
        with self.assertRaisesRegex(ValueError, "estimate"):
            w.reported_changes.bind(
                claim.model_copy(
                    update={"text": "The effect is exactly {{C26}} percentage points."}
                ),
                values,
            )

    def test_no_cross_issuer_multiple_periods_or_unsigned_changes(self):
        for change in (
            {"available": "2024-08-31"},
            {"kind": "wayback"},
            {"publisher": "Another Issuer"},
            {"locator": "period ended 2024-05-04"},
            {"edition": "https://example.org/filing.pdf"},
        ):
            self.assertFalse(self.derive(**change))
        for old, new in (
            ("13 weeks", "26 weeks"),
            ("3.1%", "2.1%"),
            ("2.0%", "0.0%"),
            ("5.0% decrease", "5.0% increase"),
            ("average ticket", "wholesale prices"),
            ("The comparable", "If the comparable"),
        ):
            self.assertFalse(self.derive(text=self.obs.text.replace(old, new)))
        self.assertFalse(
            self.derive(
                text=self.obs.text + " " + self.obs.text.replace("5.0%", "5.1%")
            )
        )
        self.assertFalse(
            w.reported_changes.derive(
                "What was the margin?", self.task.cutoff, {"P1": self.obs.public()}
            )
        )


class SupplementTests(TestCase):
    def setUp(self):
        from dataclasses import replace

        self.task = w.Task("What changed in the area sales forecast?", "2024-01-10")
        self.old = Passage(
            "Quarterly results",
            "https://example.org/a",
            "https://example.org/a",
            "Issuer",
            "2024-01-01",
            "sec_filing",
            "p. 1",
            "Sales increased over the period as service revenue improved.",
        )
        self.early = replace(
            self.old,
            locator="p. 2",
            text="Sales in the western area increased by 12 percent as capacity improved.",
        )
        self.late = replace(
            self.old,
            available="2024-01-12",
            title="Later outcome",
            url="https://example.org/after",
            text="The later actual result came in much lower than the sales estimate.",
        )
        self.unsafe = replace(
            self.early,
            url="http://example.org/insecure",
            text="The insecure unreleased series should remain out of context.",
        )

    def run_supplement(self, ask):
        return w.evidence_supplement(
            self.task,
            {},
            {"P1": self.old},
            [self.old, self.early, self.late, self.unsafe],
            ask,
        )

    def test_selector_sees_only_eligible_sources_and_returns_no_prose(self):
        ask = Mock(return_value=json.dumps({"selections": ["E1"]}))
        self.assertEqual(self.run_supplement(ask), [self.early])
        stage, request, limit = ask.call_args.args
        self.assertEqual(limit, 1024)
        self.assertEqual(stage, "research.supplement")
        self.assertEqual(request["model"], "gpt-6-luna")
        self.assertGreater(ask.call_args.kwargs["keep_usd"], 0)
        self.assertEqual(set(json.loads(request["input"])["passages"]), {"E1"})
        self.assertNotIn("Later outcome", request["input"])
        self.assertNotIn("insecure", request["input"])
        self.assertEqual(
            request["text"]["format"]["schema"]["properties"]["selections"]["items"][
                "enum"
            ],
            ["E1"],
        )

    def test_reject_duplicate_unknown_or_free_text_and_skip_without_evidence(self):
        for result in (
            None,
            w.TRUNCATED,
            "{}",
            '{"selections":["E1","E1"]}',
            '{"selections":["E1","E8"]}',
            '{"selections":["E1"],"new_fact":"confirmed"}',
        ):
            self.assertEqual(self.run_supplement(Mock(return_value=result)), [])
        ask = Mock()
        self.assertFalse(
            w.evidence_supplement(
                self.task, {}, {"P1": self.old}, [self.old, self.late, self.unsafe], ask
            )
        )
        ask.assert_not_called()
