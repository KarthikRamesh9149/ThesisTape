"""Unsigned product counts in running prose must retain their actor, sign and scale."""

import unittest

from evaluations.financegym_v2 import workflow
from scripts.disney_hulu_case import CaseError


class ProseCounts(unittest.TestCase):
    source = (
        "In domestic deliveries, this total includes a number of Northstar Atlas trucks "
        "(6,634), Spring vans and Ion Atlas aircraft (1,013)."
    )
    claim = "Atlas trucks contributed {{P1|6,634}} deliveries, while Atlas aircraft contributed {{P1|1,013}}."
    quote = "Atlas trucks (6,634), Spring vans and Ion Atlas aircraft (1,013)"

    def compile(self, text, source=None, quote=None):
        source = self.source if source is None else source
        item = workflow.Claim(
            mode="fact",
            text=text,
            citations=[workflow.core.Ref(passage="P1", quote=quote or source)],
        )
        p = {
            "text": source,
            "edition": "https://example.org/report",
            "url": "https://example.org/report",
        }
        return workflow.compile_claim(
            item,
            workflow.Task("How many products were delivered?", "2024-07-12"),
            {"P1": p},
            {},
        )

    def test_separate_named_counts_and_exact_original_citation_survive_rendering(self):
        report = self.compile(self.claim, quote=self.quote)
        self.assertEqual(
            report["text"],
            "Atlas trucks contributed 6,634 deliveries, while Atlas aircraft contributed 1,013.",
        )
        self.assertEqual(report["citations"], [{"passage": "P1", "quote": self.quote}])
        self.assertEqual(report["pids"], ["P1"])
        self.assertEqual(report["calculation_ids"], [])
        reported = "We shipped Northstar Beacon machines (233) this week."
        self.assertEqual(
            self.compile(
                "Beacon machines accounted for {{P1|233}} deliveries.", reported
            )["text"],
            "Beacon machines accounted for 233 deliveries.",
        )

    def test_cannot_infer_sign_from_financials_rates_tables_or_ambiguous_prose(self):
        claim = "Atlas trucks accounted for {{P1|6,634}} deliveries."
        for source in (
            "Revenue from Atlas trucks (6,634).",
            "This total includes costs for a number of Atlas trucks (6,634).",
            "We sold a number of Atlas trucks (6,634) million dollars.",
            "This total includes a decrease in the number of Atlas trucks (6,634).",
            "The number includes Atlas trucks (6,634).",
            "Consolidated statements of income: Atlas trucks (6,634) March 2024 (6,212)",
            "We shipped Atlas trucks (6,634%) last year.",
            "We shipped Atlas trucks (6,634) basis points.",
            "We shipped Atlas trucks (-6,634) last year.",
            "We shipped Atlas trucks (6,634.0) last year.",
            "We shipped Northstar Atlas trucks (6,634) and Beacon trucks (6,634).",
        ):
            with (
                self.subTest(source=source),
                self.assertRaises((ValueError, CaseError)),
            ):
                self.compile(claim, source)
        # The accounting sign remains usable when the source and report preserve it.
        negative = "The financial statement shows a net loss of (6,634)."
        self.assertIn(
            "(6,634)",
            self.compile("Reported net loss was {{P1|(6,634)}}.", negative)["text"],
        )

    def test_reject_wrong_actor_units_scope_missing_quoted_name_and_edited_values(self):
        for bad in (
            "Beacon trucks accounted for {{P1|6,634}} deliveries.",
            "Atlas aircraft accounted for {{P1|6,634}} deliveries.",
            "Ion Atlas trucks accounted for {{P1|6,634}} deliveries.",
            "Atlas trucks and Beacon trucks accounted for {{P1|6,634}} deliveries.",
            "Atlas trucks produced {{P1|6,634}} million dollars.",
            "Atlas trucks produced {{P1|6,634}}%.",
            "Atlas trucks accounted for -{{P1|6,634}} deliveries.",
            "Atlas trucks accounted for ({{P1|6,634}}) deliveries.",
            "Atlas trucks accounted for {{P1|6,635}} deliveries.",
            "Atlas trucks accounted for {{P1|634}} deliveries.",
            "Atlas trucks accounted for {{P1|1,013}} deliveries.",
        ):
            with self.subTest(text=bad), self.assertRaises((ValueError, CaseError)):
                self.compile(bad, quote=self.quote)
        for short in ("6,634", "(6,634)", "trucks (6,634)"):
            with self.subTest(quote=short), self.assertRaises((ValueError, CaseError)):
                self.compile(
                    "Atlas trucks accounted for {{P1|6,634}} deliveries.", quote=short
                )
        rate = (
            "The adjustment for Atlas trucks was (6,634%). We delivered 6,634 trucks."
        )
        with self.assertRaises((ValueError, CaseError)):
            self.compile(
                "Atlas trucks accounted for {{P1|6,634}} deliveries.",
                rate,
                "was (6,634%)",
            )
        self.assertIn(
            "6,634 trucks",
            self.compile(
                "We delivered {{P1|6,634}} trucks.", rate, "We delivered 6,634 trucks"
            )["text"],
        )
