"""Keep the future paired comparison reproducible and the answer keys out of agent inputs."""

import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest.mock import Mock, patch

from test_financegym_v2_web_holdout import InvalidPlan

from evaluations.financegym_v2.evaluator import cross_domain_check as study
from evaluations.financegym_v2.workflow import Task, first_request
from scripts.sol_baseline import json_bytes


class CrossDomainRegistration(unittest.TestCase):
    def test_advancement_requires_complete_pairs_and_forecast_gains_on_two_events(self):
        events = [q["case"] for q in study.load("questions.json")]
        rows = [
            {
                "case": event,
                "arm": arm,
                "pre": 0.75,
                "forward_process": 2 / 3,
                "realized": 0,
            }
            for event in events
            for arm in ("single", "team")
        ]
        comparison = {"assignments": rows, "sealed_sha256": "sealed"}
        states = {(r["case"], r["arm"]): "complete" for r in rows}
        self.assertEqual(study.advancement(comparison, states)["decision"], "hold")
        rows[1]["realized"] = 1
        result = study.advancement(comparison, states)
        self.assertTrue(result["requirements"]["team_forward_above_single"])
        self.assertFalse(result["requirements"]["forward_gain_on_at_least_two_events"])
        rows[3]["realized"] = 1
        result = study.advancement(comparison, states)
        self.assertEqual(result["decision"], "advance_to_broader_pilot")
        self.assertEqual(result["forward_gain_events"], events[:2])
        self.assertAlmostEqual(result["forward_percent"]["team"], 100 * (1 / 3 + 1 / 4))
        states[(events[0], "single")] = "qualified"
        self.assertEqual(study.advancement(comparison, states)["decision"], "hold")
        states[(events[0], "single")] = "complete"
        rows[1]["pre"] = 0.25
        result = study.advancement(comparison, states)
        self.assertFalse(result["requirements"]["team_historical_at_least_68_percent"])
        self.assertFalse(result["requirements"]["team_historical_at_least_single"])
        rows[-1] = rows[0]
        with self.assertRaisesRegex(ValueError, "both arms"):
            study.advancement(comparison, states)

    def test_all_eight_bounded_requests_exclude_evaluator_material(self):
        plan = study.prepare()
        rows = plan["assignments"]
        self.assertEqual(plan, study.prepare())
        self.assertEqual(sum(Decimal(t["cap_usd"]) for t in rows), Decimal(2))
        self.assertEqual(len({t["case"] for t in rows}), 8)
        rubrics, outcomes = study.load("rubric.json"), study.load("outcomes.json")
        for i in range(0, len(rows), 2):
            first, second = rows[i : i + 2]
            self.assertEqual(first["event"], second["event"])
            self.assertEqual({first["arm"], second["arm"]}, {"single", "team"})
            self.assertEqual(first["arm"], "team" if (i // 2) % 2 else "single")
            for row in (first, second):
                request = json_bytes(
                    first_request(Task(row["question"], row["cutoff"]), row["arm"])
                )
                self.assertEqual(study.digest(request), row["first_request_sha256"])
                for ref in (rubrics[row["event"]], outcomes[row["event"]]):
                    self.assertNotIn(ref["source"].encode(), request)
                self.assertNotIn(
                    outcomes[row["event"]]["observation"], request.decode()
                )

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

    def test_current_campaign_denies_eight_reports_before_provider_construction(self):
        factory = Mock(side_effect=AssertionError("Unexpected provider construction"))
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "nov26/cross-domain-pilot"
            with self.assertRaisesRegex(ValueError, "USD 4 limit"):
                study.launch(
                    study.prepare()["registration"],
                    Decimal(2),
                    Decimal(300),
                    factory,
                    run=folder,
                    admission=Path(tmp) / "admission.json",
                )
            factory.assert_not_called()
            self.assertFalse((folder / "started.json").exists())

    def test_eight_test_double_failures_resume_and_reach_the_blind_reader(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "evaluator"
            shutil.copytree(study.DATA, data)
            folder = root / "nov26/cross-domain-pilot"
            provider = InvalidPlan()
            factory = Mock(return_value=provider)
            plan = study.prepare()
            archive = root / "charges.json"
            archive.write_bytes(
                json_bytes(
                    {
                        "version": 1,
                        "assignments": {},
                        "sha256": study.test_spend._digest({}),
                        "totals": study.test_spend._summary({}),
                    }
                )
            )
            with patch.object(study.test_spend, "ARCHIVE", archive):

                def run():
                    return study.launch(
                        plan["registration"],
                        Decimal(2),
                        Decimal(300),
                        factory,
                        run=folder,
                        admission=data / "admission.json",
                    )

                result = run()
                self.assertEqual(result["terminal"], 8)
                self.assertEqual(result["campaign"]["calls"], provider.calls)
                self.assertEqual(result, run())
                factory.assert_called_once()
                study.test_spend.seal(root, archive)
                reports = study.paired_web_grade.reports(folder, data)
            self.assertEqual(list(reports.values()), [""] * 8)
            grader = study.paired_web_grade.grading_material(False, data)
            grader.prepare(root / "grading", reports)
            reader = (root / "grading/reader/reports.json").read_bytes()
            self.assertEqual(len(json.loads(reader)), 8)
            self.assertNotIn(b'"arm"', reader)
            for entry in study.load("outcomes.json").values():
                self.assertNotIn(entry["source"].encode(), reader)
            directory = root / "grading"
            sheet = directory / "reader/sheet.json"
            zeros = json.loads(sheet.read_bytes())
            for entry in zeros.values():
                for group in ("pre", "forward_process"):
                    for mark in entry[group]:
                        mark["points"] = 0
            marked = root / "marks.json"
            marked.write_bytes(json_bytes(zeros))
            gate = directory / "operator/advancement.json"

            def grade(action):
                return study.paired_web_grade.grade(
                    action,
                    directory,
                    marked,
                    folder=folder,
                    data=data,
                    decision=study.advancement,
                )

            with (
                patch.object(study.test_spend, "ARCHIVE", archive),
                redirect_stdout(StringIO()),
            ):
                with self.assertRaisesRegex(ValueError, "Seal the original sheet"):
                    grade("score")
                grade("seal")
                self.assertFalse(gate.exists())
                scored = grade("score")
                self.assertEqual(scored, grade("score"))
            result = json.loads(gate.read_bytes())
            self.assertEqual(result, scored["advancement"])
            self.assertEqual(result["complete"], 0)
            self.assertEqual(result["enrolled"], 8)
            self.assertEqual(result["decision"], "hold")
            self.assertFalse(result["requirements"]["team_forward_at_least_22_percent"])
            self.assertEqual(
                result["sealed_grade_sha256"], study.digest(marked.read_bytes())
            )
