"""Limits, restored earnings signals and preservation of earlier evidence."""

from unittest import TestCase

from pydantic import ValidationError

from evaluations.financegym_v2 import assurance
from evaluations.financegym_v2 import issuer_events as ie
from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evaluator import contract_demo


class BoundResearch(TestCase):
    def test_credit_results_and_each_side_of_a_deal(self):
        self.assertTrue(
            ie.relevant("How did credit costs affect the card segment in Q1?")
        )
        self.assertFalse(ie.credit_results("Will the cost of credit fall?"))
        para = "Retail credit losses of $4 million rose due to delinquencies on credit cards."
        self.assertEqual(
            list(ie.additional_context([para], "Q2 retail credit losses")),
            [(para, "credit performance")],
        )
        voices = [
            f"Combining our research and customer support teams can improve access, said {name}, CEO of the group."
            for name in ("Amy Wu", "Tim Wells")
        ]
        self.assertEqual(
            [
                x
                for x, _ in ie.additional_context(
                    [voices[0], *voices], "How defensible is this acquisition?"
                )
            ],
            voices,
        )
        self.assertFalse(
            list(ie.additional_context(voices, "What drove higher margins?"))
        )

    def test_deadline_must_be_the_actual_words_from_the_question(self):
        row = "Regulatory approval remains outstanding."
        base = {
            "P1": {
                "url": "https://example.com/filing",
                "text": row,
                "proof": {"locator": "terms"},
            }
        }
        task = w.Task("Will it close by the end of April 2025?", "2024-06-04")

        def compile_deadline(s):
            c = w.Claim(
                text="We expect closing by the {{Q|" + s + "}} if approval arrives.",
                mode="interpretation",
                citations=[w.core.Ref(passage="P1", quote=row)],
            )
            return w.compile_claim(c, task, base, {})["text"]

        self.assertIn("end of April 2025", compile_deadline("end of April 2025"))
        for change in (
            "end of May 2025",
            "end of April 2026",
            "start of April 2025",
            "end of April 2025 at $10",
        ):
            with self.assertRaises(ValueError):
                compile_deadline(change)

    def test_contributions_need_full_quoted_bridge_and_correct_sign(self):
        date = "13 Weeks Ended 3/30/2024"
        basis = "Net Revenue Year over Year % Change"
        names = "Organic % Change, Non-GAAP Measure(a) Organicvolume(b) Effective net pricing"
        total = "Total 4 % 1 — 5 % (2) 7"
        p = {
            "kind": ie.KIND,
            "locator": "EX-99.1 table · company",
            "text": " | ".join(
                [date, "Impact of", basis + " Reported % Change " + names, total]
            ),
        }
        cites = [date, basis, names, total]
        for value, phrase in (
            ("7", "Effective net pricing contributed about "),
            ("(2)", "Organic volume contributed "),
        ):
            self.assertTrue(ie.contribution_points(p, value, cites, phrase))
            for i in range(len(cites)):
                self.assertFalse(
                    ie.contribution_points(p, value, cites[:i] + cites[i + 1 :], phrase)
                )
            self.assertFalse(
                ie.contribution_points(p, value, cites, "Sales increased by ")
            )
        for bad in ("2", "7", "5", "(7)"):
            self.assertFalse(
                ie.contribution_points(p, bad, cites, "Organic volume added ")
            )
        wrong = total.replace("5 %", "4 %")
        self.assertFalse(
            ie.contribution_points(
                dict(p, text=p["text"].replace(total, wrong)),
                "7",
                cites[:-1] + [wrong],
                "Effective net pricing added ",
            )
        )

    def test_followups_allow_edition_lookups_but_cannot_consume_the_step_in_one_title(
        self,
    ):
        asks = []
        task, docs = contract_demo.case()

        def ask(stage, body, limit, **kwargs):
            if stage == "research.evidence":
                asks.append(limit)
            return contract_demo.response(stage, body, limit)

        w.research(task, lambda jobs, cutoff: docs, ask, arm="adaptive")
        self.assertEqual(asks, [2800])
        with self.assertRaises(ValidationError):
            w.Research(
                open_pages=[],
                searches=[
                    {"query": "earnings date", "titles": ["x" * 97], "filing_terms": ""}
                ],
            )

    def test_quarterly_bullet_and_recognition_horizon_stay_separate(self):
        q = "Will the company's revenue growth slow next quarter given remaining performance obligations?"
        expected = [
            "Third Quarter FY27 Revenue Guidance of $12.5 billion, up 6% year on year",
            "Current Remaining Performance Obligations of $18 billion, up 8%.",
        ]
        other = [
            "Full year FY27 Revenue Guidance of $50 billion, up 9%.",
            "Forward-looking statements about third quarter revenue guidance of $12 billion.",
            "Current remaining performance obligations do not always equal delivered sales.",
        ]
        self.assertEqual(ie.revenue_signals([*other, *expected], q), expected)
        self.assertFalse(ie.revenue_signals(expected, "When will the merger close?"))

    def test_qualify_multipart_caveat_only_after_new_bound_evidence(self):
        gap = "The supplied excerpts do not give the prior rate or separate usage, price and mix effects."
        claim = w.Claim(
            mode="fact",
            text=gap + " Revenue growth improved.",
            citations=[w.core.Ref(passage="P2", quote="Revenue growth improved.")],
        )

        def compiled(v):
            return {
                "text": v.text,
                "citations": v.citations,
                "pids": [r.passage for r in v.citations],
                "calculation_ids": [],
            }

        fresh = w.Claim(
            mode="fact",
            text="The company quantified last year's growth.",
            citations=[
                w.core.Ref(
                    passage="P3", quote="The company quantified last year's growth."
                )
            ],
        )

        def merge(old, available):
            result, issue = assurance.merge(
                w.Answer(need="R1", claims=[old]),
                w.Answer(need="R1", claims=[fresh]),
                [compiled(old)],
                compiled,
                new_passages=available,
                gap_witness=old.text.split(".")[0] + ".",
            )
            self.assertIsNone(issue)
            return result.claims[0]

        self.assertEqual(merge(claim, {"P5"}), claim)
        scoped = merge(claim, {"P3"})
        self.assertEqual(scoped.text, claim.text.replace("supplied", "initially cited"))
        self.assertEqual(scoped.citations, claim.citations)
        for cue in ("a 12% decline", "a drop, but report a loss"):
            protected = claim.model_copy(
                update={"text": claim.text.replace("the prior rate", cue)}
            )
            self.assertEqual(merge(protected, {"P3"}), protected)
