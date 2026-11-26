"""Keep the future paired comparison reproducible and the answer keys out of agent inputs."""

import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from evaluations.financegym_v2.evaluator import cross_domain_check as study
from evaluations.financegym_v2.workflow import Task, first_request
from scripts.sol_baseline import json_bytes


class CrossDomainRegistration(unittest.TestCase):
    def test_all_eight_bounded_requests_exclude_evaluator_material(self):
        plan = study.prepare()
        rows = plan["assignments"]
        self.assertEqual(plan, study.prepare())
        self.assertEqual(sum(Decimal(t["case_cap_usd"]) for t in rows), Decimal(2))
        rubrics, outcomes = study.load("rubric.json"), study.load("outcomes.json")
        for i in range(0, len(rows), 2):
            first, second = rows[i : i + 2]
            self.assertEqual(first["case"], second["case"])
            self.assertEqual({first["arm"], second["arm"]}, {"single", "team"})
            self.assertEqual(first["arm"], "team" if (i // 2) % 2 else "single")
            for row in (first, second):
                request = json_bytes(
                    first_request(Task(row["question"], row["cutoff"]), row["arm"])
                )
                self.assertEqual(study.digest(request), row["first_request_sha256"])
                for ref in (rubrics[row["case"]], outcomes[row["case"]]):
                    self.assertNotIn(ref["source"].encode(), request)
                self.assertNotIn(outcomes[row["case"]]["observation"], request.decode())

    def test_extra_agent_input_is_rejected_before_preparation(self):
        cases = study.load("questions.json")
        cases[0]["outcome"] = "answer key"
        with (
            patch.object(study, "load", return_value=cases),
            self.assertRaisesRegex(ValueError, "prompt alone"),
        ):
            study.prepare()

    def test_tampered_source_fails_before_text_matching(self):
        key = next(iter(study.load("rubric.json")))
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            (cache / f"rubric-{key}.html").write_text(
                json.dumps(study.load("rubric.json")[key]["witnesses"])
            )
            with self.assertRaisesRegex(ValueError, "Original source changed"):
                study.verify_sources(cache)
