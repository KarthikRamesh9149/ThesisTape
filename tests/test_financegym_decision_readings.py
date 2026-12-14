"""Check that selected evidence survives compaction and repairs cannot cite the wrong item."""

import unittest
from dataclasses import replace

from evaluations.financegym_v2 import (
    batch_recovery,
    decision_leads,
    evidence,
    ownership,
    policy_documents,
    publisher_search,
)
from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.filing_context import expand_filing_context, wire_chars
from tests.test_financegym_v2_filing_context import Page
from tests.test_financegym_v2_ownership import CIK, HINTS, ORIGINAL, QUESTION, TICKET


class EarlierDecisions(unittest.TestCase):
    def test_same_page_pay_headline_and_revision_all_survive_without_expansion(self):
        url = "https://www.bls.gov/news.release/archives/empsit_05032024.pdf"
        date_ = "2024-05-03"
        q = "How should US payroll jobs affect the next Federal Reserve rate cut?"
        header = (
            "Total nonfarm payroll employment increased. "
            + "More jobs were added in services this month. " * 18
        )
        pay = (
            "Average hourly earnings rose 12 cents in the latest period. "
            + "The detailed series is provided in the appendix. " * 16
        )
        revised = (
            "The earlier employment estimate was revised down by 18,000. "
            + "The prior survey was supplemented by new responses. " * 15
        )
        xs = [
            p
            for number in range(1, 20)
            for p in evidence.pdf_page_passages(
                "Employment",
                url,
                "Bureau of Labor Statistics",
                date_,
                number,
                Page(
                    f"{header} {pay} {revised}"
                    if number == 2
                    else "Survey notes and descriptions. " * 9
                ),
            )
        ]
        lead = next(v for v in xs if "Total nonfarm" in v.text)
        packet = {"P1": lead}
        for p in publisher_search.macro_context(xs, q, date_, packet, 3600):
            packet[f"P{len(packet) + 1}"] = p
        got = expand_filing_context(packet, xs, q, date_)
        for phrase in ("Total nonfarm", "revised down", "rose 12 cents"):
            self.assertTrue(
                any(phrase in p.text and p.locator == "p. 2" for p in got.values()),
                phrase,
            )
        self.assertLessEqual(wire_chars(got.values()), wire_chars(packet.values()))
        for p in got.values():
            self.assertTrue(any(p.text in view for view in p.page_views))
        self.assertFalse(
            list(publisher_search.macro_context(xs, q, "2024-05-02", {}, 3600))
        )
        self.assertTrue(
            policy_documents.relevant(
                "Is a bigger interest rate cut likely at the Federal Reserve meeting?"
            )
        )
        self.assertFalse(
            policy_documents.relevant("Is a bigger cut in shipping rates likely?")
        )

    def test_visible_public_indices_only_and_a_named_decision(self):
        q = "Are the merger approvals likely to delay closing?"
        self.assertIn("closing within", decision_leads.forecast_focus(q))
        self.assertIn(
            "growth rate", decision_leads.forecast_focus("Will growth accelerate?")
        )
        self.assertFalse(
            decision_leads.forecast_focus("What does the announced price imply?")
        )
        p = evidence.Passage(
            "Deal",
            "https://investor.example.com/a",
            "https://investor.example.com/a",
            "Issuer",
            "2024-04-21",
            "issuer_release",
            "para. 2",
            "Expected to close in the second half of 2024, subject to regulatory approval.",
        )
        rows = {
            "P2": p,
            "P3": replace(p, available="2024-04-22"),
            "P4": replace(p, url="http://issuer.example.com"),
            "P5": replace(p, kind="wikimedia_revision"),
        }
        matches = decision_leads.leads(q, rows, "2024-04-21")
        self.assertEqual(list(matches.values()), [["P2"], ["P2"]])
        self.assertFalse(
            decision_leads.leads(
                "What are the latest reported net sales?", rows, "2024-04-21"
            )
        )

    def test_ownership_form_title_is_bound_but_numbers_still_need_evidence(self):
        start, end = ownership.window(QUESTION, "2024-02-26")
        p = ownership.transactions(
            ORIGINAL.read_bytes(), TICKET, CIK, HINTS, start, end
        )[0][-1]
        proof = {"P1": {**p.public(), "proof": {"locator": p.locator}}}
        quote = "The Rule 10b5-1 checkbox is marked for the filing."
        claim = w.Claim(
            mode="fact",
            text="The Form 4 shows a marked Rule 10b5-1 checkbox.",
            citations=[w.core.Ref(passage="P1", quote=quote)],
        )
        case = w.Task(QUESTION, "2024-02-26")

        def compile(text=claim.text, source=proof):
            return w.compile_claim(
                claim.model_copy(update={"text": text}), case, source, {}
            )["text"]

        self.assertEqual(compile(), claim.text)
        for word in (
            "Form 5",
            "Form 40",
            "Form 4/A",
            "Form 4.2",
            "Form 4 million",
            "Form 4%",
            "Form 4 for 99 shares",
            "Form 4◇",
            "Form 4/A-1",
        ):
            with self.subTest(word=word), self.assertRaises(ValueError):
                compile(claim.text.replace("Form 4", word))
        with self.assertRaises(ValueError):
            compile(claim.text.replace("10b5-1", "10b5-2"))
        for change in [
            {"kind": "wayback"},
            {"title": "Form 4"},
            {"available": "2024-02-27"},
            {"url": "https://www.sec.gov.other.example/doc"},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                compile(source={"P1": {**proof["P1"], **change}})

    def test_recovery_cannot_grade_an_objection_as_an_answer(self):
        def prompt():
            return w.typed_prompt(w.MODEL, "Review", {}, batch_recovery.RecoveryReview)

        data = prompt()
        batch_recovery.constrain_review(data, {"R1": {}}, {"F1": {"owners": ["R1"]}})
        d = data["text"]["format"]["schema"]["$defs"]
        self.assertEqual(
            set(d["Verdict"]["properties"]["item"]["enum"]), {"R1", *w.FIELDS}
        )
        self.assertEqual(d["Resolution"]["properties"]["finding"]["enum"], ["F1"])
        self.assertEqual(d["Resolution"]["properties"]["item"]["enum"], ["R1"])
        self.assertNotIn(
            "enum",
            prompt()["text"]["format"]["schema"]["$defs"]["Verdict"]["properties"][
                "item"
            ],
        )
        self.assertIn("Never splice", data["instructions"])
