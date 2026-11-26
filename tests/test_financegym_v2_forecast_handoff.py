import copy
import json
import unittest

from evaluations.financegym_v2 import workflow
from evaluations.financegym_v2.evaluator import contract_demo


class ForecastHandoffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.task, documents = contract_demo.case()
        cls.writer = {}

        def respond(stage, prompt, limit):
            raw = contract_demo.response(stage, prompt, limit)
            if stage == "forecast.analyze":
                payload = json.loads(prompt["input"])
                cls.sources = {
                    k: {**p, "proof": {"locator": p["locator"]}}
                    for k, p in payload["passages"].items()
                }
                cls.needs = payload["needs"]
                cls.idea = json.loads(raw)["hypotheses"][0]
                cls.group = {**cls.idea, "need": "R1, R2"}
                raw = json.dumps({"hypotheses": [cls.group]})
            if stage == "lead.memo":
                cls.writer = json.loads(prompt["input"])
            return raw

        cls.result = workflow.research(
            cls.task, lambda jobs, cutoff: documents, respond
        )

    def verified(self, idea):
        notes = workflow.OutlookNotes.model_validate({"hypotheses": [idea]})
        return workflow.verified_forecasts(
            notes, self.needs, self.task, self.sources, {}
        )

    def test_shared_forecast_reaches_real_writer_once(self):
        self.assertEqual(self.writer["forecast_notes_to_verify"], [self.group])
        self.assertEqual(
            self.result["forecast_handoff"], {"proposed": 1, "forwarded": 1}
        )
        self.assertEqual(workflow.release(self.result), self.result["memo"])

    def test_valid_single_and_joint_scopes_keep_the_same_evidence(self):
        for scope, expected in (
            ("R1", "R1"),
            ("outlook", "outlook"),
            ("R2 and R1", "R2, R1"),
            ("R2, and R1", "R2, R1"),
        ):
            with self.subTest(scope=scope):
                self.assertEqual(
                    self.verified({**self.idea, "need": scope}),
                    [{**self.idea, "need": expected}],
                )

    def test_invalid_or_duplicated_scope_drops_the_entire_note(self):
        for scope in (
            "R1, R22",
            "R1, outlook",
            "R1 and",
            "R1,R1",
            "R1 / R2",
            "R1, R2 extra",
            "R0",
            "R01",
            "",
            "R1,, R2",
        ):
            with self.subTest(scope=scope):
                self.assertEqual(self.verified({**self.idea, "need": scope}), [])

    def test_each_side_still_needs_conditional_language_and_exact_evidence(self):
        for side in ("call", "countercase"):
            for change in ("mode", "language", "quote", "date"):
                with self.subTest(side=side, change=change):
                    idea = copy.deepcopy(self.group)
                    claim = idea[side]
                    if change == "mode":
                        claim["mode"] = "fact"
                    elif change == "language":
                        claim["text"] = "Management reported the announced agreement."
                    elif change == "quote":
                        claim["citations"][0]["quote"] = (
                            "This passage was never published."
                        )
                    else:
                        ref = claim["citations"][0]["passage"]
                        claim["text"] += (
                            " A signal could arrive on {{" + ref + "|November 29}}."
                        )
                    self.assertEqual(self.verified(idea), [])
