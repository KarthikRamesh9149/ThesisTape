import json
import unittest
from dataclasses import replace

from evaluations.financegym_v2 import workflow
from evaluations.financegym_v2.evaluator import contract_demo


class RepairSearch(unittest.TestCase):
    def test_failed_existing_item_can_find_new_dated_evidence(self):
        task, originals = contract_demo.case()
        query = "Disney Hulu original appraisal agreement"
        supplement = replace(
            originals[0],
            title="Earlier agreement",
            edition="https://example.org/earlier",
            url="https://example.org/earlier",
            text="The original appraisal agreement establishes a joint process.",
        )
        later = replace(
            supplement,
            available="2025-06-09",
            edition="https://example.org/later",
            url="https://example.org/later",
            text="Later appraisal settlement and price.",
        )
        searches, evidence = [], {}

        def discover(jobs, cutoff):
            self.assertEqual(cutoff, task.cutoff)
            queries = [j.query for j in jobs]
            searches.append(queries)
            return [supplement, later] if query in queries else originals

        def ask(stage, prompt, limit):
            payload = json.loads(prompt["input"])
            if stage in ("lead.memo", "lead.revise", "review.recheck"):
                evidence[stage] = {k: v["text"] for k, v in payload["passages"].items()}
            result = json.loads(contract_demo.response(stage, prompt, limit))
            if stage == "review.initial":
                verdict = next(c for c in result["checks"] if c["item"] == "R2")
                verdict.update(
                    grade="partial",
                    reason="Locate the prior agreement. Search terms: " + query,
                )
            return json.dumps(result)

        result = workflow.research(task, discover, ask)
        self.assertEqual(result["state"], "complete")
        self.assertEqual(searches[-1], [query])
        self.assertNotIn(supplement.text, evidence["lead.memo"].values())
        self.assertIn(supplement.text, evidence["lead.revise"].values())
        self.assertEqual(evidence["lead.revise"], evidence["review.recheck"])
        for k, v in evidence["lead.memo"].items():
            self.assertEqual(evidence["lead.revise"][k], v)
        self.assertNotIn(later.text, evidence["lead.revise"].values())

    def test_only_known_failed_items_can_request_new_searches_and_old_queries_are_reused(
        self,
    ):
        task, docs = contract_demo.case()
        known = workflow.Need(
            anchor="Disney",
            question="How much did Disney owe?",
            search={
                "query": "Disney transaction",
                "titles": ["Disney"],
                "filing_terms": "",
            },
        )
        jobs = []

        def fetch(queries, cutoff):
            jobs.extend(queries)
            return []

        def verdict(key, grade, query):
            return workflow.Verdict(
                item=key,
                grade=grade,
                witness="A source witness",
                reason="Check the record. Search terms: " + query,
            )

        review = workflow.Review(
            checks=[
                verdict("R1", "direct", "Do not look this up"),
                verdict("R9", "partial", "Unknown review item"),
                verdict("R2", "partial", "DISNEY TRANSACTION"),
                verdict("reversal", "partial", "Next signed agreement"),
                verdict("mechanism", "partial", "Do not send a third query"),
            ],
            missed_question_parts=[],
            unsupported_claims=[],
        )
        evidence = {"P1": docs[0]}
        workflow.recover_evidence(
            review,
            {"R1": known, "R2": known},
            task,
            evidence,
            list(docs),
            ["Disney transaction"],
            fetch,
        )
        self.assertEqual([j.query for j in jobs], ["Next signed agreement"])
        self.assertLessEqual(len(evidence), 5)
        self.assertEqual(evidence["P1"], docs[0])
        self.assertLessEqual(
            sum(len(p.text) for k, p in evidence.items() if k != "P1"), 2400
        )
