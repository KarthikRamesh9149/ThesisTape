"""Admission and data isolation for the signed final diagnostic, with no paid transport."""

import json
import shutil
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from evaluations.financegym_v2 import test_spend
from evaluations.financegym_v2.evaluator import (
    final_web_holdout as final,
)
from evaluations.financegym_v2.evaluator import (
    web_holdout_grade as original_grade,
)
from evaluations.financegym_v2.evaluator import (
    web_holdout_study as original_study,
)
from scripts.sol_baseline import json_bytes


class FinalWebHoldoutTests(unittest.TestCase):
    def public_fixture(self, destination):
        destination.mkdir()
        for name in (
            "README.md",
            "lock.json",
            "lock.sig",
            "signer.pem",
            "questions.json",
        ):
            shutil.copyfile(final.DATA / name, destination / name)
        return destination

    def test_profiles_are_independent_and_prepare_only_opens_questions(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = self.public_fixture(Path(tmp) / "public")
            original_data, original_run = original_study.DATA, original_study.RUN_NAME
            study, grader = final.harness(data)
            other, other_grader = final.harness(data)
            self.assertIsNot(study, original_study)
            self.assertIsNot(grader, original_grade)
            self.assertIsNot(study, other)
            self.assertIs(grader.study, study)
            self.assertIs(other_grader.study, other)
            self.assertIs(original_grade.study, original_study)
            self.assertEqual(
                (original_study.DATA, original_study.RUN_NAME),
                (original_data, original_run),
            )
            self.assertEqual((study.DATA, study.RUN_NAME), (data, final.RUN_NAME))
            self.assertNotEqual(study.RUN_NAME, original_run)

            with patch.object(study, "locked", wraps=study.locked) as opened:
                plan = study.prepare()
            opened.assert_called_once_with("questions.json")
            self.assertEqual(len(plan["assignments"]), 2)
            self.assertEqual(plan["seeded_editions"], 0)
            self.assertEqual(Decimal(plan["maximum_usd"]), Decimal("0.50"))
            for row in plan["assignments"]:
                self.assertEqual(row["source_mode"], "public-web")
                self.assertEqual(row["arm"], "team")
                self.assertEqual(Decimal(row["cap_usd"]), Decimal("0.25"))

    def test_modified_registration_is_rejected_before_study_or_grader_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = self.public_fixture(Path(tmp) / "modified")
            lock = data / "lock.json"
            lock.write_bytes(lock.read_bytes() + b"\n")
            with (
                patch.object(final, "isolated") as loader,
                self.assertRaisesRegex(ValueError, "signature"),
            ):
                final.harness(data)
            loader.assert_not_called()

    def test_post_verification_substitution_is_rejected_for_grading_and_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            data = self.public_fixture(base / "substituted")
            study, grader = final.harness(data)
            registration = study.prepare()["registration"]
            name = "grader/outcomes.json"
            replacement = json_bytes({"substitute": {"verdict": "fixture"}})
            (data / "grader").mkdir()
            (data / name).write_bytes(replacement)
            lock = data / "lock.json"
            replacement_lock = json.loads(lock.read_bytes())
            replacement_lock[name] = final.digest(replacement)
            lock.write_bytes(json_bytes(replacement_lock))

            with self.assertRaisesRegex(ValueError, "signed preregistration"):
                grader.study.locked(name)
            provider = Mock()
            with self.assertRaisesRegex(ValueError, "signed manifest"):
                study.launch(
                    registration,
                    Decimal("0.50"),
                    provider,
                    root=base / "runs",
                    archive=base / "charges.json",
                )
            provider.assert_not_called()
            self.assertFalse((base / "runs").exists())

    def test_launch_requires_matching_registration_and_full_available_reservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            study, _ = final.harness(self.public_fixture(base / "public"))
            reg = study.prepare()["registration"]
            root = base / "runs"
            root.mkdir()
            archive = base / "test-charges.json"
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
            provider = Mock(return_value=None)
            for registration, amount in (
                (reg, "0.49"),
                (reg, "0.51"),
                ("wrong", "0.50"),
            ):
                with (
                    self.subTest(amount=amount, valid_registration=registration == reg),
                    self.assertRaisesRegex(ValueError, "full"),
                ):
                    study.launch(
                        registration,
                        Decimal(amount),
                        provider,
                        root=root,
                        archive=archive,
                    )
            provider.assert_not_called()
            self.assertFalse((root / "nov26").exists())

            with (
                patch.object(test_spend, "TEST_LIMIT", Decimal("0.49")),
                self.assertRaisesRegex(ValueError, "exceed"),
            ):
                study.launch(reg, Decimal("0.50"), provider, root=root, archive=archive)
            provider.assert_not_called()
            with (
                patch.object(test_spend, "TEST_LIMIT", Decimal("0.50")),
                self.assertRaisesRegex(ValueError, "explicit provider"),
            ):
                study.launch(reg, Decimal("0.50"), provider, root=root, archive=archive)
            provider.assert_called_once_with()
