"""Offline counterexamples from the paired development screen, with fictional issuers."""

import json
import unittest
from decimal import Decimal

from evaluations.financegym_v2 import (
    assurance,
    issuer_events,
    ownership,
    research_policy,
)
from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evaluator import contract_demo
from tests.test_financegym_announcements import PARENT, ROW


class SearchAndForecastTests(unittest.TestCase):
    def test_price_volume_bridge_beats_duplicate_sales_totals(self):
        def table(heading, values):
            return (
                f"<table><tr><th>{heading}</th></tr><tr><td>{values}</td></tr></table>"
            )

        total = table(
            "September 2023 quarter reported sales change versus prior year",
            "Total sales increased 6% in reported terms.",
        )
        bridge = table(
            "September 2023 price mix volume organic sales",
            "All categories combined 7% 1% (1)% 7%",
        )
        q = "September 2023 quarter reported sales change versus prior year. Explain pricing, volume and organic growth."
        found = issuer_events.tables(total + total + bridge, q)
        self.assertIn("price mix volume", found[0])

    def test_lost_title_still_resolves_the_whole_issuer(self):
        question = "At Alder & Black's September quarter 2023 report, what drove sales?"
        task = w.Task(question, "2023-10-20")
        search = w.core.Search(
            query="Alder & Black FY 2024 sales",
            titles=["Alder & Black FY 2024"],
            filing_terms="October 2024",
        )
        clean = research_policy.safe_search(search, task)
        self.assertNotIn("2024", clean.model_dump_json())
        self.assertEqual(list(ownership.named_issuers(question)), ["Alder & Black"])
        hints = issuer_events.hints(clean.titles, question)
        directory = {
            "0": {"cik_str": 30, "ticker": "BL", "title": "Black"},
            "1": {"cik_str": 31, "ticker": "AB", "title": "The Alder & Black Company"},
        }
        self.assertEqual(
            ownership.issuers(directory, hints, question), [("31", ["Alder & Black"])]
        )
        directory["2"] = {"cik_str": 32, "ticker": "ABL", "title": "Alder & Black"}
        self.assertFalse(ownership.issuers(directory, hints, question))

    def test_distinct_label_same_url_and_styled_words(self):
        def links(labels):
            return PARENT.replace(
                b'<a href="x.htm">Quarterly <b>earnings release</b></a>',
                b"".join(b'<a href="x.htm">' + label + b"</a>" for label in labels),
            )

        body = links([b"99.1", b"<b>Ne</b>ws Release", b"Press Release"])
        self.assertEqual(issuer_events.announcements(body, ROW), ["x.htm"])
        old = links([b"99.1", b"<b>Ne</b>ws Release"])
        self.assertEqual(issuer_events.announcements(old, ROW, version=4), [])
        self.assertEqual(issuer_events.announcements(old, ROW), ["x.htm"])
        self.assertEqual(
            issuer_events.announcements(links([b"News", b"Release"]), ROW), []
        )
        self.assertEqual(
            issuer_events.announcements(links([b"99.1", b"Unaudited"]), ROW), []
        )

    def test_adaptive_forecast_compact_contract_and_protected_review(self):
        task, docs = contract_demo.case()
        calls = {}

        def ask(stage, prompt, limit, **opts):
            calls[stage] = prompt, limit, opts
            return contract_demo.response(stage, prompt, limit)

        result = w.research(task, lambda jobs, cutoff: docs, ask, arm="adaptive")
        prompt, limit, options = calls["forecast.analyze"]
        self.assertEqual(prompt["model"], "gpt-6.3-astra")
        self.assertEqual(limit, 3400)
        # A small packet protects a 3,800 input plus 1,700 output Astra
        # review, with another seven cents reserved for the Sol draft.
        self.assertEqual(options["keep_usd"], Decimal(".176"))
        self.assertEqual(calls["lead.memo"][2]["keep_usd"], Decimal(".106"))
        self.assertEqual(calls["review.initial"][0]["model"], "gpt-6.3-astra")
        spec = prompt["text"]["format"]["schema"]["properties"]["hypotheses"]
        self.assertEqual(spec["maxItems"], 2)
        self.assertNotIn("three distinct hypotheses", prompt["instructions"])
        self.assertIn("review.initial", calls)
        self.assertEqual(w.release(result), result["memo"])
        self.assertTrue(
            json.loads(calls["lead.memo"][0]["input"])["forecast_notes_to_verify"]
        )

    def test_neutral_direction_is_not_an_explicit_lean(self):
        self.assertTrue(
            assurance.unranked(
                "The evidence does not favor acceleration over a slowdown."
            )
        )
        self.assertTrue(
            assurance.unranked(
                "This is plausible but does not establish that it is more likely than acceleration."
            )
        )
        for text in (
            "I would lean towards no acceleration given softer pricing.",
            "Demand will probably not accelerate, though the evidence does not establish why.",
            "Volume does not favor acceleration. Pricing outweighs volume.",
            "The evidence does not favor acceleration. I expect a slowdown.",
        ):
            self.assertFalse(assurance.unranked(text))


class RepairScopeTests(unittest.TestCase):
    question = "What happened in fourth-quarter 2023 sales? Will first-quarter margin exceed the prior-year quarter?"

    def test_relative_horizon_with_explicit_annual_comparison(self):
        raw = "I would lean toward {{Q|first-quarter 2024}} margin exceeding last year's level."

        def render(text=raw, mode="conditional", q=self.question):
            return w.question_horizon.relative_quarter(text, mode, q, w.adjacent_units)

        self.assertEqual(
            render(), raw.replace("{{Q|first-quarter 2024}}", "first-quarter")
        )
        named = raw.replace("toward ", "toward Acorn's ")
        self.assertEqual(render(named), named)
        self.assertEqual(
            render(named, q=self.question.replace("in fourth", "in Acorn's fourth")),
            named.replace("{{Q|first-quarter 2024}}", "first-quarter"),
        )
        dated = "My forecast for {{Q|first-quarter 2024}} is a gain against the same quarter a year earlier."
        self.assertEqual(
            render(dated, "interpretation"),
            dated.replace("{{Q|first-quarter 2024}}", "the first quarter"),
        )
        for bad in (
            raw.replace("2024", "2025"),
            raw.replace("first-", "second-"),
            raw.replace("2024}}", "2024}}%"),
            raw.replace("I would lean toward", "The release reported"),
        ):
            self.assertEqual(render(bad), bad)
        self.assertEqual(render(mode="fact"), raw)
        self.assertEqual(render(q=self.question + " Compare fiscal 2022 too."), raw)
        self.assertEqual(
            render(q=self.question.replace("prior-year quarter", "original target")),
            raw,
        )
        self.assertEqual(
            render(q=self.question.replace("Will first", "Will fiscal first")), raw
        )

    def test_new_evidence_can_supersede_only_the_exact_gap_statement(self):
        gap = (
            "The supplied excerpts do not establish the quarterly traffic contribution."
        )
        fact = "The disclosed split is for the full year."
        new = "Traffic accounted for most comparable revenue growth in the quarter."

        def claim(text, pid):
            return w.Claim(
                mode="fact",
                text=text,
                citations=[
                    w.core.Ref(passage=pid, quote="Comparable revenue increased")
                ],
            )

        def compile_one(c):
            return {
                "text": c.text,
                "citations": [r.model_dump() for r in c.citations],
                "calculation_ids": [],
                "pids": [r.passage for r in c.citations],
            }

        def apply(text, fresh, witness=gap):
            c = claim(text, "P1")
            return assurance.merge(
                w.Answer(need="R1", claims=[c]),
                w.Answer(need="R1", claims=[claim(new, "P2")]),
                [compile_one(c)],
                compile_one,
                new_passages=fresh,
                gap_witness=witness,
            )

        old = gap + " " + fact
        revised, failure = apply(old, {"P2"})
        self.assertIsNone(failure)
        self.assertEqual([c.text for c in revised.claims], [fact, new])
        self.assertEqual([c.citations[0].passage for c in revised.claims], ["P1", "P2"])
        self.assertEqual(apply(fact, {"P2"}, fact)[0].claims[0].text, fact)
        self.assertEqual(apply(old, {"P3"})[0].claims[0].text, old)
        self.assertEqual(apply(old, {"P2"}, fact)[0].claims[0].text, old)
        self.assertEqual(apply(old, set())[0].claims[0].text, old)
        self.assertEqual(apply(gap, {"P2"})[0].claims[0].text, new)
        for qualified in (
            "The supplied excerpts do not establish revenue, but confirm a net profit.",
            "The supplied excerpts do not establish a 5% rise.",
        ):
            self.assertEqual(
                apply(qualified, {"P2"}, qualified)[0].claims[0].text, qualified
            )

        # The protected witness can belong to the second sentence. A fresh
        # fact can resolve one of several missing pieces without resolving all.
        prefix = (
            "The supplied excerpts do not verify cash flow, liquidity or buyback size."
        )
        prior = claim(prefix + " " + fact, "P1").model_copy(
            update={"mode": "interpretation"}
        )

        def scope(c=prior, witness=fact, mode="fact", fresh=("P2",)):
            addition = claim(
                "The issuer reported quarterly cash flow.", "P2"
            ).model_copy(update={"mode": mode})
            merged, issue = assurance.merge(
                w.Answer(need="R1", claims=[c]),
                w.Answer(need="R1", claims=[addition]),
                [compile_one(c)],
                compile_one,
                new_passages=fresh,
                protected_suffix=witness,
            )
            self.assertIsNone(issue)
            self.assertEqual(merged.claims[0].citations, c.citations)
            return merged.claims[0].text

        self.assertEqual(scope(), prior.text.replace("supplied", "initially cited"))
        self.assertEqual(scope(witness=prefix), prior.text)
        self.assertEqual(scope(mode="conditional"), prior.text)
        self.assertEqual(scope(fresh=("P3",)), prior.text)
        for version in ("cash of $100", "cash, but confirm profits"):
            old_gap = prior.model_copy(
                update={"text": prior.text.replace("cash flow", version)}
            )
            self.assertEqual(scope(old_gap), old_gap.text)
