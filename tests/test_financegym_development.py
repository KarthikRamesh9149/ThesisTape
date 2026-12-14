"""Counterexamples observed in public-web development and independent negative controls."""

import unittest
from copy import deepcopy

from evaluations.financegym_v2 import financial_drivers, research_policy
from evaluations.financegym_v2 import workflow as w
from scripts.disney_hulu_case import CaseError


class ReleaseEvidence(unittest.TestCase):
    def test_multiple_sentences_in_verbatim_verdict(self):
        a = "The group grew 12% after the merger."
        b = "Its East division grew 19% in constant currency."
        c = "Price contributed more than units did."
        link = " [P1, p. 3](<https://issuer.example/a.pdf#page=3>)"
        group = [
            {"line_number": 2 * i, "text": t, "rendered": t + link}
            for i, t in enumerate([a, b, c])
        ]
        lines = [a + link, "", b + link, "", c + link]
        self.assertTrue(w.witnessed(a + " " + b, group, lines))
        self.assertTrue(w.witnessed(b + " " + c, group, lines))
        self.assertTrue(w.witnessed(a + " " + b + " " + c, group, lines))
        for bad in (
            a + " " + c,
            b + " " + a,
            a.replace("12", "13") + " " + b,
            a[:-1] + " " + b,
            a + "  " + b,
            a + " " + b[:-2],
        ):
            self.assertFalse(w.witnessed(bad, group, lines))
        self.assertFalse(w.witnessed(a + " " + b, group[:1], lines))
        self.assertFalse(
            w.witnessed(
                a + " " + b, group, [a + link, "", b + link.replace("P1", "P2")]
            )
        )
        self.assertFalse(w.witnessed(a + " " + b, group, [a + link, c, b + link]))
        bad = deepcopy(group)
        bad[0]["line_number"] = -1
        self.assertFalse(w.witnessed(a, bad, [a + link]))

    def compile(
        self,
        phrase,
        quote="The A320 aircraft entered service in February.",
        question="Why might fourth-quarter deliveries rise?",
    ):
        claim = w.Claim(
            text=phrase,
            mode="interpretation",
            citations=[{"passage": "P1", "quote": quote}],
        )
        return w.compile_claim(
            claim,
            w.Task(question, "2024-03-01"),
            {
                "P1": {
                    "text": quote,
                    "edition": "https://issuer.example/a.pdf",
                    "url": "https://issuer.example/a.pdf#page=1",
                    "locator": "p. 1",
                    "available": "2024-02-28",
                }
            },
            {},
        )["text"]

    def test_product_requires_literal_identity_and_local_context(self):
        self.assertEqual(
            self.compile("The A320 entered service."), "The A320 entered service."
        )
        self.assertEqual(
            self.compile("The H200 ramp began.", "The H200 platform began shipping."),
            "The H200 ramp began.",
        )
        self.assertEqual(
            self.compile("Shipments of {{P1|A320}} began."), "Shipments of A320 began."
        )
        for bad in (
            "The A321 entered service.",
            "The A320% increase came first.",
            "It cost $A320.",
            "The A320 million deliveries.",
            "We added 320 aircraft.",
        ):
            with self.assertRaises((CaseError, ValueError)):
                self.compile(bad)
        for bad, quote in (
            ("A320", "The A3200 aircraft was available."),
            ("FY2023", "The FY2023 model improved."),
            ("P17", "The P17 family joined."),
            ("A320", "A320 revenue accounts rose."),
        ):
            with self.assertRaises((CaseError, ValueError)):
                self.compile("We expect the " + bad + " to ship.", quote)

    def test_ordinal_quarter_from_question_is_only_a_period(self):
        self.assertEqual(
            self.compile("Look for {{Q|fourth-quarter}} delivery changes."),
            "Look for fourth-quarter delivery changes.",
        )
        for name in (
            "first-quarter",
            "fourth-quarter 2025",
            "4%",
            "third fiscal quarter",
        ):
            with self.assertRaises((CaseError, ValueError)):
                self.compile("Look for {{Q|" + name + "}} delivery changes.")

    def test_channels_are_structural(self):
        for q, k in (
            ("How will a new tender offer change borrowing costs?", "transactions"),
            ("Does the revised order book justify growth?", "orders"),
            ("What does a fiscal deficit mean for consumption?", "fiscal"),
            ("Could higher UK mortgage rates change sales?", "property"),
            ("Could a fall in AUD/CAD improve the margin?", "currency"),
            ("What changes next?", "operations"),
        ):
            out = financial_drivers.hypotheses(q, research_policy.lenses(q))
            self.assertEqual(next(iter(out)), k)
            self.assertIn("discriminator", out[k])
            self.assertLessEqual(len(out), 2)
            self.assertNotIn(q, str(out))

    def test_ungrounded_prompt_retains_context(self):
        q = w.Task(
            "How does lender stress affect the Federal Reserve in March 2023? Explain the decision.",
            "2023-03-24",
        )
        job = w.core.Search(
            query="Fed increase by 75 basis points March 2023",
            titles=["Federal Reserve"],
            filing_terms="",
        )
        safe = research_policy.safe_search(job, q, "Explain the decision")
        self.assertNotIn("75", safe.query)
        self.assertIn("March 2023", safe.query)
        self.assertIn("Federal Reserve", safe.query)

    def test_extra_formula_pass_only_if_all_required_items_and_exact_proof_survive(
        self,
    ):
        value = {
            "value": "238.5",
            "unit": "billion yen",
            "label": "Implied operating profit",
            "expression": "360.0 − 121.5",
            "evidence_ids": ["P18", "P21"],
        }
        memo = (
            "## Checked calculations\n\n"
            + w.verified_arithmetic.formula("C4", value)
            + ". [P18](<https://source.example/a>) [P21](<https://source.example/b>)"
        )
        payload = {
            "exact_memo": memo,
            "calculations": {"C4": value},
            "needs": {"R1": None},
        }
        report = w.Review(
            checks=[
                w.Verdict(
                    grade="direct",
                    item=k,
                    witness="360.0 − 121.5 = 238.5",
                    reason="Correct arithmetic",
                )
                for k in ["R1", *w.FIELDS, "C4"]
            ],
            missed_question_parts=[],
            unsupported_claims=[],
        )
        self.assertEqual(
            len(w.decode(report.model_dump_json(), w.Review, payload).checks),
            len(w.FIELDS) + 1,
        )
        for case in ["wrong", "number", "item", "incomplete", "duplicate", "source"]:
            obj = deepcopy(report)
            data = deepcopy(payload)
            if case == "wrong":
                obj.checks[-1].grade = "wrong"
            elif case == "number":
                obj.checks[-1].witness = "360.0 − 121.5 = 239.5"
            elif case == "item":
                obj.checks[-1].item = "C3"
            elif case == "incomplete":
                obj.checks.pop(0)
            elif case == "source":
                data["exact_memo"] = memo.replace("[P18]", "[P17]")
            else:
                obj.checks.append(obj.checks[-1])
            with self.assertRaises(w.ModelContractError):
                w.decode(obj.model_dump_json(), w.Review, data)
