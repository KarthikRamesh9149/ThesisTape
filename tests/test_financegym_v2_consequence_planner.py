import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evaluations.financegym_v2 import test_spend
from evaluations.financegym_v2.evaluator import consequence_planner as runner
from scripts.disney_hulu_case import CaseError
from scripts.sol_baseline import json_bytes
from scripts.sol_provider import Result


class LocalTransport:
    def __init__(self):
        self.calls = 0
        self.interrupt = False
        self.contexts = []

    def count(self, _):
        return 130

    def generate(self, request):
        self.calls += 1
        if self.interrupt:
            raise TimeoutError("No confirmed response")
        ctx = json.loads(request["input"])
        self.contexts.append(set(ctx))
        q = ctx["question"]
        plan = {
            "requires_calculation": False,
            "needs": [
                {
                    "anchor": q,
                    "question": q,
                    "search": {"query": q, "titles": [], "filing_terms": ""},
                }
            ],
        }
        return Result(
            {
                "id": f"response-{self.calls}",
                "model": request["model"],
                "status": "completed",
                "service_tier": "default",
                "usage": {
                    "input_tokens": 130,
                    "input_tokens_details": {},
                    "output_tokens": 100,
                },
                "output": [
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": json.dumps(plan)}],
                    }
                ],
            },
            f"request-{self.calls}",
            0,
        )


class PlannerAdmissionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.question_file = self.dir / "public.jsonl"
        cases = [
            {
                "task_id": f"case-{i}",
                "question": f"How will agreement {i} affect revenue?",
                "cutoff": "2021-01-01",
            }
            for i in range(48)
        ]
        self.enterContext(patch.object(runner.study, "samples", return_value=cases))
        self.plan = runner.prepare(self.question_file)
        self.root = self.dir / "runs"
        self.archive = self.dir / "archive.json"
        self.archive.write_bytes(
            json_bytes(
                {
                    "version": 1,
                    "assignments": {},
                    "sha256": test_spend._digest({}),
                    "totals": test_spend._summary({}),
                }
            )
        )
        self.transport = LocalTransport()

    def run_plans(self, make=None, registration=None):
        return runner.launch(
            self.question_file,
            registration or self.plan["registration"],
            runner.MAXIMUM,
            make or (lambda: self.transport),
            root=self.root,
            archive=self.archive,
            witness=self.dir / "witness.json",
            historical_spend=lambda: {
                "settled_estimate_usd": "1",
                "outstanding_usd": "0",
            },
        )

    def test_questions_only_replay_and_restore(self):
        with self.assertRaises(ValueError):
            self.run_plans(registration="wrong")
        self.assertFalse(self.transport.calls)
        results = self.run_plans()
        self.assertTrue(all(x["status"] == "valid" for x in results.values()))
        self.assertEqual(len(results), 24)
        self.assertEqual(self.transport.calls, 24)
        self.assertTrue(
            all(
                keys == {"question", "cutoff", "comparison_rule"}
                for keys in self.transport.contexts
            )
        )

        def forbidden():
            self.fail("Replay constructed another provider")

        self.assertEqual(self.run_plans(forbidden), results)
        ledger = test_spend.report(self.root, self.archive, require_terminal=True)
        self.assertEqual(ledger["outstanding_usd"], "0")
        witness = self.dir / "witness.json"
        witness.unlink()
        with self.assertRaisesRegex(ValueError, "admission"):
            self.run_plans(forbidden)

    def test_uncertain_dispatch_stops_without_a_retry(self):
        self.transport.interrupt = True
        with self.assertRaises(TimeoutError):
            self.run_plans()
        self.transport.interrupt = False
        with self.assertRaisesRegex(CaseError, "Unconfirmed"):
            self.run_plans()
        self.assertEqual(self.transport.calls, 1)
