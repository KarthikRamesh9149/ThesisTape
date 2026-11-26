import json
import unittest

from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evaluator import contract_demo
from scripts.verified_arithmetic import formula


class ReviewFeedbackTests(unittest.TestCase):
    def run_missing_answer(self, correct):
        task, passages = contract_demo.case()
        requests = {}

        def answer(stage, prompt, limit):
            payload = requests[stage] = json.loads(prompt["input"])
            out = json.loads(contract_demo.response(stage, prompt, limit))
            if stage == "lead.memo":
                out["answers"] = out["answers"][:1]
            if stage in {"review.initial", "review.recheck"} and not payload[
                "item_text"
            ].get("R2"):
                out["checks"].append(
                    {
                        "item": "R2",
                        "grade": "direct",
                        "witness": payload["item_text"]["R1"][0],
                        "reason": "The answer is excellent. See P999.",
                    }
                )
            if stage == "lead.revise" and not correct:
                out = {"answers": [], "outlook": None}
            return json.dumps(out)

        result = w.research(task, lambda jobs, cutoff: passages, answer)
        return result, requests

    def test_actual_writer_receives_missing_item_and_real_passage_ids(self):
        result, requests = self.run_missing_answer(correct=True)
        initial = requests["review.initial"]
        self.assertEqual(initial["unanswered_items"], ["R2"])
        self.assertNotIn("unanswered_items", requests["review.recheck"])
        hint = " ".join(requests["lead.revise"]["repair"]["R2"])
        self.assertIn("No answer text rendered under R2.", hint)
        self.assertIn("Related wording appears in R1 (P", hint)
        self.assertNotIn("excellent", hint)
        self.assertNotIn("P999", hint)
        self.assertIn("The final price was still unknown", w.release(result))
        self.assertEqual(result["state"], "complete")
        self.assertNotEqual(
            result["history"][0]["reviewed_sha256"],
            result["history"][1]["reviewed_sha256"],
        )

    def test_unchanged_empty_item_with_positive_grade_stays_withheld_after_recheck(
        self,
    ):
        result, requests = self.run_missing_answer(correct=False)
        self.assertEqual(requests["review.recheck"]["unanswered_items"], ["R2"])
        self.assertEqual(result["state"], "withheld")
        self.assertTrue(
            any(
                "No answer text rendered under R2" in reason
                for reason in result["reasons"]["R2"]
            )
        )
        with self.assertRaisesRegex(ValueError, "No reviewed complete report"):
            w.release(result)

    def setUp(self):
        self.texts = {
            "R1": "The earlier payment was conditional.",
            "R2": "The appraisal could raise consideration.",
        }
        self.blocks = {}
        self.lines = []
        for key, text in self.texts.items():
            pid = "P" + key[1:]
            line = f"{text} [{pid}, section](<https://source.example/{pid}>)"
            self.blocks[key] = [
                {
                    "text": text,
                    "line_number": len(self.lines),
                    "rendered": line,
                    "pids": [pid],
                }
            ]
            self.lines.extend([line, ""])

    def review(self, quote, disputed=False):
        target = w.Verdict(
            item="R3",
            grade="direct",
            witness=quote,
            reason="This answer is already complete using P999.",
        )
        review = w.Review(
            checks=[
                *(
                    w.Verdict(
                        item=k, grade="direct", witness=v, reason="Matches this answer."
                    )
                    for k, v in self.texts.items()
                ),
                target,
            ],
            missed_question_parts=[],
            unsupported_claims=[
                w.Unsupported(
                    item="R2",
                    witness=self.texts["R2"],
                    reason="The evidence does not support the claim.",
                )
            ]
            if disputed
            else [],
        )
        return target, review

    def test_quote_across_items_gives_hints_only_for_supported_claims(self):
        target, review = self.review("\n".join(self.texts.values()), disputed=True)
        hint = w.quotation_issue(target, self.blocks, {}, review, self.lines, {})
        self.assertIn("R1 (P1), R2.", hint)
        self.assertNotIn("P2", hint)
        self.assertNotIn("P999", hint)
        issues = {"R1": ["Incomplete source verification."]}
        finding = w.assess(
            "\n".join(self.lines), self.blocks, issues, ["R1", "R2", "R3"], review
        )["R3"]
        self.assertIn("Related wording appears in R1, R2.", finding[0])
        self.assertNotIn("(P", finding[0])

    def test_missing_grade_keeps_the_reviewers_critique_and_locates_a_genuine_lead(
        self,
    ):
        target, review = self.review(self.texts["R1"])
        target = target.model_copy(
            update={
                "grade": "missing",
                "reason": "Explain what could raise the payment.",
            }
        )
        review = review.model_copy(update={"checks": [*review.checks[:-1], target]})
        findings = w.assess(
            "\n".join(self.lines), self.blocks, {}, ["R1", "R2", "R3"], review
        )
        self.assertEqual(findings["R3"][0], target.reason)
        self.assertIn("Related wording appears in R1 (P1)", findings["R3"][1])

    def test_invented_quote_changed_render_or_unverified_peer_cannot_supply_a_passage(
        self,
    ):
        target, review = self.review("The final price was ninety billion dollars.")
        hint = w.quotation_issue(target, self.blocks, {}, review, self.lines, {})
        self.assertNotIn("Related wording", hint)
        self.assertNotIn("P999", hint)
        target, review = self.review(self.texts["R1"])
        changed = [
            self.lines[0].replace("source.example", "other.example"),
            *self.lines[1:],
        ]
        self.assertNotIn(
            "Related wording",
            w.quotation_issue(target, self.blocks, {}, review, changed, {}),
        )
        for changes in ({"grade": "partial"}, {"witness": self.texts["R2"]}):
            with self.subTest(changes=changes):
                checks = [
                    review.checks[0].model_copy(update=changes),
                    *review.checks[1:],
                ]
                edited = review.model_copy(update={"checks": checks})
                hint = w.quotation_issue(
                    target, self.blocks, {}, edited, self.lines, {}
                )
                self.assertIn("Related wording appears in R1.", hint)
                self.assertNotIn("(P", hint)

    def test_unique_rendered_calculation_with_exact_references_is_a_repair_lead(self):
        value = {
            "value": "238.5",
            "unit": "billion yen",
            "label": "Implied operating profit",
            "expression": "360.0 − 121.5",
            "evidence_ids": ["P18", "P21"],
        }
        calculations = {"C4": value}
        quote = "360.0 − 121.5 = 238.5"

        def row(cid):
            return (
                formula(cid, value)
                + ". [P18](<https://source.example/a>) [P21](<https://source.example/b>)"
            )

        lines = ["## Checked calculations", "", row("C4")]
        self.assertEqual(
            w.quoted_calculation(quote, lines, calculations), "C4 (P18, P21)"
        )
        target, review = self.review(quote)
        failures = w.assess(
            "\n".join(lines),
            {},
            {},
            ["R3"],
            review.model_copy(update={"checks": [target]}),
            calculations,
        )
        self.assertIn("from checked calculation C4 (P18, P21)", failures["R3"][0])
        for changed, values in [
            (lines[1:], calculations),
            (lines[:2] + [row("C4").replace("238.5", "238.6")], calculations),
            (lines[:2] + [row("C4").replace("[P18]", "[P21]")], calculations),
            (lines[:2] + [row("C4") + " [P9](<https://other.example>)"], calculations),
            (lines + [row("C5")], {**calculations, "C5": value}),
        ]:
            with self.subTest(lines=changed):
                self.assertIsNone(w.quoted_calculation(quote, changed, values))
        self.assertIsNone(w.quoted_calculation("238.5", lines, calculations))
