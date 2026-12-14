import shutil
import tempfile
import unittest
from pathlib import Path

from evaluations.financegym_v2.evaluator import seen_regressions as regression
from scripts.disney_hulu_case import CaseError
from scripts.run_checkpoint import load
from scripts.sol_baseline import json_bytes


class SeenRegressionsTests(unittest.TestCase):
    def test_registration_is_reproducible_and_retrospective(self):
        plan = regression.prepare()
        signature = plan.pop("registration")
        self.assertEqual(signature, regression.digest(json_bytes(plan)))
        self.assertEqual((plan["provider_calls"], plan["maximum_usd"]), (0, "0"))
        cases = [row["case"] for row in plan["assignments"]]
        self.assertEqual(cases, ["berkshire-2024q2", "chip-tariff"])
        self.assertEqual(plan["fresh_run_design"]["order"], cases)
        self.assertEqual(plan["fresh_run_design"]["max_usd_for_both"], "0.50")
        self.assertEqual(
            plan["fresh_run_design"]["stop_on_first"], ["failed", "withheld"]
        )

    def test_archived_costs_alone_cannot_reconstruct_a_missing_run(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            self.assertRaisesRegex(CaseError, "Expected a regular file"),
        ):
            regression.audit(Path(tmp), regression.test_spend.ARCHIVE)

    def test_rejects_changed_search_or_task_before_stage_replay(self):
        row = regression.prepare()["assignments"][1]
        tranche = regression.CASES[1][1]
        path = Path("nov26") / tranche / row["case"]
        original = regression.test_spend.RUNS / path / "team"
        if not (original / "run.json").exists():
            self.skipTest("Private chip generation journals unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / path
            shutil.copytree(original, directory / "team")
            args = (tranche, root, regression.test_spend.ARCHIVE)
            with self.assertRaisesRegex(CaseError, "Historical task"):
                regression.inspect({**row, "cutoff": "2024-06-30"}, *args)
            web = directory / "web-team"
            web.mkdir()
            key = next(iter(load(original / "run.json")["web_receipts"]))
            (web / (key + ".json")).write_bytes(b"{}")
            with self.assertRaisesRegex(CaseError, "Historical web receipt"):
                regression.inspect(row, *args)
