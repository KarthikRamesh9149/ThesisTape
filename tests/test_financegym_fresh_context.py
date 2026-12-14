"""Adversarial checks for bare target numbers, context omitted by ranking and clipped answers."""

import unittest
from dataclasses import replace
from types import SimpleNamespace

from evaluations.financegym_v2 import (
    evidence,
    gateway,
)
from evaluations.financegym_v2 import (
    research_policy as policy,
)
from evaluations.financegym_v2 import (
    workflow as w,
)
from scripts.disney_hulu_case import CaseError

DAY = "2023-11-15"


class ContextChecks(unittest.TestCase):
    def test_labelled_reporting_period_survives_but_untrusted_quantities_do_not(self):
        task = w.Task("How did national output change and why?", "2024-05-15")
        for term in (
            "Statistics December 2023 quarter",
            "Sales fiscal 2023 third-quarter earnings",
            "Profit FY2023 third quarter",
        ):
            job = w.core.Search(query=term, titles=[term], filing_terms=term)
            self.assertEqual(policy.safe_search(job, task), job)
        for term in (
            "2023 quarter",
            "2023 thirds",
            "2023 quarters",
            "2 quarters",
            "two-thirds",
            "2023 third payment",
            "December 2025 quarter",
            "December 2023 quarter up 12%",
            "fiscal 2023 third quarter 815 deliveries",
            "fiscal 2025 third quarter",
            "$2023 quarter",
            "June 2023 quarter $19 per share",
        ):
            with self.subTest(term=term):
                self.assertTrue(policy.ungrounded(term, task))

    def test_strip_unknown_targets_from_plans_search_fields_and_open_requests(self):
        task = w.Task(
            "How credible is Aerobee's 2023 guidance to deliver 610 aircraft?", DAY
        )
        for target in (
            "735 deliveries",
            "deliveries 735",
            "deliveries 1,412",
            "delivery pace 34.6",
            "sales of 17 units",
            "735 aircraft",
        ):
            with self.subTest(target=target):
                self.assertTrue(policy.ungrounded(target, task))
                job = w.core.Search(
                    query="Aerobee " + target,
                    titles=["Aerobee", target],
                    filing_terms=target,
                )
                clean = policy.safe_search(job, task)
                self.assertEqual(clean.titles, ["Aerobee"])
                self.assertEqual(clean.filing_terms, "")
                self.assertNotIn(target, clean.query)
        for allowed in (
            "610 aircraft",
            "August 14, 2023",
            "2023-11-08 10-Q 8-K",
            "SEC Form 4 Exhibit 99.1",
        ):
            self.assertFalse(policy.ungrounded(allowed, task))
        self.assertTrue(
            policy.ungrounded(
                "deliveries 610", w.Task("Does Aerobee expect 1610 deliveries?", DAY)
            )
        )

    def test_exact_reopened_annual_target_within_same_capture_only(self):
        original = "https://aerobee.example.org/news"
        stamp = "20231113000000"
        url = "https://web.archive.org/web/" + stamp + "/" + original
        head = "Aerobee confirms annual guidance and underlying assumptions."
        source = {
            "title": "Aerobee",
            "url": url,
            "kind": "wayback",
            "available": "2023-11-13",
            "blocks": [head],
            "proof": {
                "original_url": original,
                "capture": stamp,
                "original_sha256": "a" * 64,
            },
        }
        q = "How credible is Aerobee's annual delivery guidance and the free cash flow outlook?"
        blocks = [
            head,
            "On this basis the company targets for 2023:",
            "610 aircraft deliveries;",
            "Free cash flow of $2 billion.",
            "Contact us.",
        ]
        archive = SimpleNamespace(originals={(url, "a" * 64): blocks})
        results = {"request": {"max_date": DAY}, "sources": [source, source]}
        add = gateway.target_context(archive, results, q, DAY)
        self.assertEqual(len(add), 1)
        self.assertIn("610 aircraft deliveries", add[0].text)
        self.assertIn("Free cash flow of $2 billion", add[0].text)
        self.assertNotIn("Contact us", add[0].text)
        self.assertEqual(add[0].edition, url)
        self.assertIn(add[0], evidence.find_primary({}, add, q, DAY).values())
        self.assertEqual(
            gateway.target_context(SimpleNamespace(originals={}), results, q, DAY), []
        )
        with self.assertRaises((CaseError, ValueError)):
            gateway.target_context(archive, results, q, "2023-11-10")
        with self.assertRaises((CaseError, ValueError)):
            gateway.target_context(
                archive,
                dict(results, request={"max_date": "2023-11-10"}),
                q,
                "2023-11-10",
            )

    def test_post_sale_holding_is_relevant_but_later_holdings_are_excluded(self):
        q = "What does the share sale imply for the remaining stake in Aero?"
        url = "https://example.org/article"
        item = evidence.Passage(
            "Filing",
            url,
            url,
            "News",
            DAY,
            "wayback",
            "archived passage",
            "After selling shares the investor now holds 30 million shares of Aero.",
        )
        self.assertIn(item, evidence.find_primary({}, [item], q, DAY).values())
        self.assertFalse(
            evidence.find_primary({}, [replace(item, available="2023-11-16")], q, DAY)
        )

    def test_no_truncated_claim_at_the_response_schema_boundary(self):
        claim = w.Claim(
            mode="fact",
            text="The order book improved.".ljust(785, "x") + " The size was a",
            citations=[{"passage": "P1", "quote": "The order book improved."}],
        )
        self.assertEqual(len(claim.text), 800)
        url = "https://example.org/letter"
        src = evidence.Passage(
            "Letter",
            url,
            url,
            "Source",
            DAY,
            "wayback",
            "archived passage",
            "The order book improved.",
        )
        with self.assertRaisesRegex(ValueError, "unfinished"):
            w.compile_claim(
                claim, w.Task("What changed in orders?", DAY), {"P1": src.public()}, {}
            )


class NamedIssuerChecks(unittest.TestCase):
    def compile(
        self,
        text,
        question="What did 2U announce to existing 2U shareholders?",
        source="2U (Nasdaq: TWOU) announced the filing of a Form 8-K.",
    ):
        claim = w.Claim(
            mode="fact", text=text, citations=[w.core.Ref(passage="P1", quote=source)]
        )
        row = {"text": source, "url": "https://example.org/source"}
        return w.compile_claim(claim, w.Task(question, DAY), {"P1": row}, {})

    def test_verified_digit_name_and_form_survive(self):
        text = "2U announced that it had filed a Form 8-K."
        result = self.compile(text)
        self.assertEqual(result["text"], text)
        self.assertEqual(result["pids"], ["P1"])
        self.assertEqual(
            self.compile("The Form 8-K announced the filing.")["pids"], ["P1"]
        )
        with self.assertRaises((CaseError, ValueError)):
            self.compile(text, source="2U reported sales on a Form 8-K.")
        with self.assertRaises((CaseError, ValueError)):
            self.compile(text, question="What did the issuer announce?")

    def test_issuer_label_never_satisfies_a_number(self):
        for text in (
            "Sales rose by 3M.",
            "Volume rose to 3M.",
            "Revenue rose to $3M.",
            "The issuer sold 3M shares.",
            "The issuer plans to pay 3M dollars.",
            "The fee was 3M%.",
            "The issuer filed Form 10.",
            "The issuer filed Form 8.",
            "Annual sales were 13M.",
        ):
            with self.subTest(text=text), self.assertRaises((CaseError, ValueError)):
                self.compile(
                    text,
                    question="What did 3M tell 3M shareholders?",
                    source="3M (NYSE: MMM) announced a Form 10-Q and Form 8-K.",
                )
