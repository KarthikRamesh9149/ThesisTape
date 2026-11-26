"""Synthetic enrollment and provider transport for the separately metered one-child protocol."""

import json
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from evaluations.financegym_v2 import batch, test_spend
from evaluations.financegym_v2.evaluator import recovery_validation as rv
from evaluations.financegym_v2.evaluator import recovery_validation_grade as grade
from evaluations.financegym_v2.evaluator import web_holdout_grade
from tests import test_financegym_v2_batch_recovery as fixture


class RecoveryValidationTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.BatchRecoveryTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.root = self.f.base / "test-runs"
        self.child = self.root / "nov26" / rv.RUN_NAME
        self.source = self.root / "nov26" / rv.final.RUN_NAME
        self.source.mkdir(parents=True)
        self.archive = self.f.base / "charges.json"
        self.archive.write_bytes(
            batch.json_bytes(
                {
                    "version": 1,
                    "assignments": {},
                    "sha256": test_spend._digest({}),
                    "totals": test_spend._summary({}),
                }
            )
        )
        simple = self.f.base / "prior.json"
        simple.write_text("{}")
        self.enterContext(patch.object(rv, "BASELINE", simple))
        self.plan = {"experiment": rv.RUN_NAME, "registration": "frozen-diagnostic"}
        self.parent = {
            "registration": rv.PARENT_REG,
            "assignments": [
                {
                    **row,
                    "case": row["task_id"],
                    "arm": "team",
                    "source_mode": "public-web",
                    "registration": rv.PARENT_REG,
                    "cap_usd": "0.25",
                }
                for row in self.f.rows
            ],
        }
        self.enterContext(
            patch.object(rv, "prepare", return_value=(self.plan, self.parent))
        )
        (self.source / "registration.json").write_bytes(batch.json_bytes(self.parent))
        (self.f.base / "team").mkdir()
        (self.f.base / "team/result.json").write_text("{}")
        self.f.first_case = self.source / self.parent["assignments"][0]["case"]
        self.f.child = self.child / self.parent["assignments"][0]["case"] / "team"

    def original(self, *, passing=0, withheld=True):
        started = {}
        for i, t in enumerate(self.parent["assignments"][: passing + int(withheld)]):
            # The fixture deliberately withholds the case pointed at by first_case.
            self.f.first_case = (
                (self.source / t["case"]) if i == passing else self.f.base
            )
            s = batch._session(self.source, t)
            result, _ = batch._generate(
                self.source, t, s, None, self.f.provider, None, started
            )
            self.assertEqual(
                result["state"], "withheld" if i == passing else "complete"
            )
        self.f.factory.reset_mock()

    def op(self, *, funded=True, **kw):
        args = (
            {
                "expected": self.plan["registration"],
                "authorized": rv.CAP,
                "credits": Decimal(1),
                "project_cap": Decimal(140),
                "make_provider": self.f.factory,
            }
            if funded
            else {}
        )
        return rv.execute(
            root=self.root,
            archive=self.archive,
            historical=lambda: {"settled_estimate_usd": "10", "outstanding_usd": "0"},
            **(args | kw),
        )

    def test_first_withheld_second_unattempted_recovery_preserves_original_and_single_quota(
        self,
    ):
        self.original()
        self.assertEqual(self.op(funded=False)["state"], "eligible")
        primary = self.f.first_case / "team/run.json"
        before = primary.read_bytes()
        paid = self.op()
        self.assertEqual(paid["state"], "complete")
        self.assertEqual(
            [r["state"] for r in paid["original_enrollment"]],
            ["withheld", "unattempted"],
        )
        self.assertEqual(paid["child_generations"], 2)
        self.assertEqual(rv.CAP, Decimal(paid["child_cap_usd"]))
        self.assertLessEqual(Decimal(paid["combined_estimated_usd"]), rv.ORIGINAL)
        self.assertEqual(before, primary.read_bytes())
        calls = self.f.provider.generated
        self.f.factory.side_effect = AssertionError("double charge")
        self.assertEqual(self.op(), paid)
        self.assertEqual(self.op(funded=False), paid)
        self.assertEqual(self.f.provider.generated, calls)
        self.assertEqual(test_spend.report(self.root, self.archive)["calls"], calls)

    def test_both_pass_and_incomplete_enrollment_never_dispatch(self):
        self.original(passing=1, withheld=False)
        with self.assertRaisesRegex(ValueError, "Incomplete enrollment"):
            self.op()
        t = self.parent["assignments"][1]
        self.f.first_case = self.f.base
        batch._generate(
            self.source,
            t,
            batch._session(self.source, t),
            None,
            self.f.provider,
            None,
            json.loads((self.source / "started.json").read_bytes()),
        )
        self.assertEqual(self.op()["state"], "no_eligible_parent")
        self.f.factory.assert_not_called()

    def test_second_case_selected_only_when_first_released(self):
        self.original(passing=1)
        result = self.op()
        self.assertEqual(result["selected"], self.parent["assignments"][1]["case"])
        self.assertEqual(
            [r["state"] for r in result["original_enrollment"]],
            ["complete", "withheld"],
        )

    def test_global_funding_and_wrong_registration_block_before_admission(self):
        self.original()
        for options in [
            {"expected": "wrong"},
            {"authorized": Decimal(".11")},
            {"project_cap": Decimal(10)},
            {"credits": Decimal(".09")},
        ]:
            with self.assertRaises(ValueError):
                self.op(**options)
        with (
            patch.object(test_spend, "TEST_LIMIT", Decimal(".01")),
            self.assertRaisesRegex(ValueError, "USD 4"),
        ):
            self.op()
        self.f.factory.assert_not_called()
        self.assertFalse((self.child / "started.json").exists())

    def test_residual_case_cap_below_ten_cents_inherits_original_spend(self):
        normal = self.f.provider.generate

        def expensive_original(payload):
            res = normal(payload)
            usage = res.body["usage"]
            usage.update(
                input_tokens=9500, output_tokens=min(1800, payload["max_output_tokens"])
            )
            usage["total_tokens"] = usage["input_tokens"] + usage["output_tokens"]
            return res

        with (
            patch.object(self.f.provider, "count", return_value=9500),
            patch.object(self.f.provider, "generate", side_effect=expensive_original),
        ):
            self.original()
        choice = self.op(funded=False)
        cap = Decimal(choice["child_cap_usd"])
        self.assertGreater(cap, 0)
        self.assertLess(cap, rv.CAP)
        self.assertEqual(cap + Decimal(choice["original_estimated_usd"]), rv.ORIGINAL)
        done = self.op()
        self.assertLessEqual(Decimal(done["combined_estimated_usd"]), rv.ORIGINAL)
        self.assertEqual(done["state"], "complete")

    def test_unknown_reviewer_charge_blocks_cheaper_retry_and_no_alternative_selected(
        self,
    ):
        self.original()
        underlying = self.f.provider.generate

        def fail(payload):
            if payload["text"]["format"]["name"] == "RecoveryReview":
                raise TimeoutError("ambiguous review")
            return underlying(payload)

        with (
            patch.object(self.f.provider, "generate", side_effect=fail),
            self.assertRaises(TimeoutError),
        ):
            self.op()
        self.f.factory.side_effect = AssertionError("rebilled ambiguous call")
        with self.assertRaisesRegex(ValueError, "Unconfirmed provider dispatch"):
            self.op()

    def test_duplicate_writer_provider_id_stops_before_reviewer(self):
        self.original()
        underlying = self.f.provider.generate

        def duplicate(payload):
            result = underlying(payload)
            result.body["id"] = "fixture-1"
            return result

        with (
            patch.object(self.f.provider, "generate", side_effect=duplicate),
            self.assertRaisesRegex(ValueError, "Duplicated"),
        ):
            self.op()
        self.assertNotIn((True, "RecoveryReview"), self.f.events)

    def test_portable_record_and_admission_witness_resist_deleted_checkpoint(self):
        self.original()
        self.op()
        test_spend.seal(self.root, self.archive)
        self.f.factory.side_effect = AssertionError("replaced paid checkpoint")
        self.child.rename(self.f.base / "moved")
        with self.assertRaisesRegex(ValueError, "Restore"):
            self.op()

    def grade_fixture(self, dest):
        case = self.parent["assignments"][0]["case"]
        access = []

        def locked(name):
            access.append(name)
            if name == "grader/rubric.json":
                return {
                    case: {
                        "source": {"url": "https://example.test/dated-filing"},
                        "items": [
                            {"criterion": "Identifies the payment", "page": "Item 8.01"}
                        ],
                        "direction_options": ["up", "down", "unclear"],
                    }
                }
            self.assertEqual(name, "grader/outcomes.json")
            self.assertTrue((dest / "operator/signed-grades.json").is_file())
            return {case: {"verdict": "up"}}

        study = SimpleNamespace(locked=locked, digest=rv.digest)
        grader = rv.final.isolated(web_holdout_grade)
        grader.study = study
        self.enterContext(
            patch.object(rv.final, "harness", return_value=(study, grader))
        )
        return access, case

    def test_independent_child_grading_has_separate_provenance_and_seals_before_reveal(
        self,
    ):
        self.original()
        self.op()
        dest = self.f.base / "child-only"
        access, case = self.grade_fixture(dest)
        result = grade.packet(dest, root=self.root, archive=self.archive)
        self.assertEqual(result["enrolled"], 1)
        self.assertEqual(access, ["grader/rubric.json"])
        material = json.loads((dest / "reader/reports.json").read_bytes())
        self.assertEqual(set(material), {case})
        self.assertNotIn("parent", material[case])
        self.assertTrue(material[case]["memo"])
        self.assertEqual(
            json.loads((dest / "operator/recovery-provenance.json").read_bytes())[
                "original_state"
            ],
            "withheld",
        )
        marks = json.loads((dest / "reader/sheet.json").read_bytes())
        for group in web_holdout_grade.GROUPS:
            for mark in marks[case][group]:
                mark.update(points=0, quote="")
        scored = grade.score(
            dest, batch.json_bytes(marks), root=self.root, archive=self.archive
        )
        self.assertFalse(scored["official_score"])
        self.assertIn("grader/outcomes.json", access)
        (dest / "operator/recovery-provenance.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "same registered recovery"):
            grade.score(
                dest, batch.json_bytes(marks), root=self.root, archive=self.archive
            )

    def test_withheld_child_is_an_empty_denominator_row(self):
        self.original()
        self.f.refuse = True
        self.assertEqual(self.op()["state"], "withheld")
        dest = self.f.base / "blank-child"
        _, case = self.grade_fixture(dest)
        grade.packet(dest, root=self.root, archive=self.archive)
        self.assertEqual(
            json.loads((dest / "reader/reports.json").read_bytes())[case]["memo"], ""
        )

    def test_interrupted_after_writer_resumes_only_fresh_review(self):
        self.original()
        native = self.f.provider.count

        def stop(prompt):
            if prompt["text"]["format"]["name"] == "RecoveryReview":
                raise OSError("paused before billing")
            return native(prompt)

        with (
            patch.object(self.f.provider, "count", side_effect=stop),
            self.assertRaises(OSError),
        ):
            self.op()
        self.assertEqual(self.op()["state"], "complete")
        self.assertEqual(self.f.events.count((True, "RecoveryPatch")), 1)
        self.assertEqual(self.f.events.count((True, "RecoveryReview")), 1)
