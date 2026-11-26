import shutil
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

from test_financegym_v2_web_holdout import InvalidPlan

from evaluations.financegym_v2 import test_spend
from evaluations.financegym_v2.evaluator import paired_web_test as study
from scripts.disney_hulu_case import CaseError
from scripts.sol_baseline import json_bytes


class MatchedTest(unittest.TestCase):
    def test_four_paid_identities_fail_independently_replay_free_and_cannot_restart(
        self,
    ):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "nov26/paired-transfer-pilot"
            archive = root / "charges.json"
            witness = root / "admission.json"
            archive.write_bytes(
                json_bytes(
                    {
                        "version": 1,
                        "assignments": {},
                        "sha256": test_spend._digest({}),
                        "totals": test_spend._summary({}),
                    }
                )
            )
            provider = InvalidPlan()
            factory = Mock(return_value=provider)
            plan = study.prepare()

            def run(allowed, prior="0"):
                return study.launch(
                    plan["registration"],
                    Decimal(allowed),
                    factory,
                    folder=folder,
                    archive=archive,
                    witness=witness,
                    historical_spend=lambda: {
                        "settled_estimate_usd": prior,
                        "outstanding_usd": "0",
                    },
                )

            with self.assertRaises(ValueError):
                run("0.68")
            with self.assertRaises(ValueError):
                run("0.67", "142.5")
            factory.assert_not_called()
            result = run("0.67")
            self.assertEqual(result["terminal"], 4)
            self.assertEqual(result["campaign"]["assignments"], 4)
            self.assertEqual(result["campaign"]["calls"], provider.calls)
            self.assertGreaterEqual(provider.calls, 4)
            self.assertEqual(result, run("0.67"))
            factory.assert_called_once()
            shutil.rmtree(folder / plan["assignments"][0]["case"])
            with self.assertRaises((ValueError, CaseError)):
                run("0.67")
            factory.assert_called_once()
