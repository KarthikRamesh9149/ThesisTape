"""End-to-end recovery accounting with a simulated transport and a real dated filing."""

import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from evaluations.financegym_v2 import batch
from evaluations.financegym_v2.evaluator import contract_demo as demo
from tests import test_financegym_v2 as fixtures


class BatchRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "batch"
        self.questions = self.base / "questions.jsonl"
        task, passages = demo.case()
        self.rows = [
            {"task_id": c * 24, "question": task.question, "cutoff": task.cutoff}
            for c in ("a", "b")
        ]
        self.addCleanup(patch.stopall)
        patch.object(batch.runner, "tasks", side_effect=lambda path: self.rows).start()
        transport = patch("evaluations.financegym_v2.web_session.PublicGateway").start()
        transport.return_value.health = []
        transport.return_value.return_value = passages
        self.provider = fixtures.MeteredPilotTests().provider()
        self.factory = Mock(return_value=self.provider)
        self.options = {
            "recover_withheld": True,
            "pool_usd": Decimal(".21"),
            "unstarted_floor_usd": Decimal(".06"),
        }
        self.ceiling = Decimal(".15")
        self.unsupported = False
        self.refuse = False
        self.wrong_owner = False
        self.arithmetic = None
        self.unchanged = False
        self.bad_amount = False
        self.extra_edit = False
        self.duplicate = False
        self.partial_patch = False
        self.events = []
        self.first_case = self.root / self.rows[0]["task_id"]
        self.child = self.first_case / "recovery/team"
        original = self.provider.generate

        def generate(payload):
            schema = payload["text"]["format"]["name"]
            context = json.loads(payload["input"])
            recovery = "prior_findings" in context
            self.events.append((recovery, schema))
            # Reuse the existing deterministic responses, changing only the condition under test.
            adapted = {
                **payload,
                "text": {
                    **payload["text"],
                    "format": {
                        **payload["text"]["format"],
                        "name": {
                            "RepairDraft": "Draft",
                            "RecoveryReview": "Review",
                            "RecoveryPatch": "Draft",
                        }.get(schema, schema),
                    },
                },
            }
            result = original(adapted)
            body = result.body
            content = body["output"][0]["content"][0]
            obj = json.loads(content["text"])
            if self.arithmetic and schema == "Plan":
                if "passages" in context:
                    pid = next(
                        k
                        for k, v in context["passages"].items()
                        if "67% by Disney and 33% by NBCU" in v["text"]
                    )
                    obj = {
                        "operations": [
                            {
                                "operator": "add",
                                "left": pid + ":67",
                                "right": pid + ":33",
                                "unit": "percent",
                                "metric": "combined ownership",
                            }
                        ]
                    }
                else:
                    obj["requires_calculation"] = True
            if schema == "RepairDraft":
                edits = []
                if self.partial_patch:
                    answer = next(v for v in obj["answers"] if v["need"] == "R2")
                    edits.append({**answer, "claims": answer["claims"][1:]})
                obj = {"answers": edits, "outlook": None}
            if (
                schema == "Review"
                and not (self.first_case / "team/result.json").exists()
            ):
                row = next(v for v in obj["checks"] if v["item"] == "R1")
                if self.partial_patch and (False, "RepairDraft") not in self.events:
                    partial = next(v for v in obj["checks"] if v["item"] == "R2")
                    partial.update(
                        grade="partial",
                        reason="Preserve the supported valuation and add the price distinction.",
                    )
                row.update(
                    grade="wrong", reason="Clarify the first payment and its condition."
                )
                if self.unsupported:
                    obj["unsupported_claims"] = [
                        {
                            "item": "R2",
                            "reason": "This claim remains unsupported in the fixture.",
                            "witness": context["item_text"]["R2"][0],
                        }
                    ]
            if recovery and schema == "RecoveryPatch" and not self.unchanged:
                item = next(v for v in obj["answers"] if v["need"] == "R1")
                item["claims"][0]["text"] = item["claims"][0]["text"].replace(
                    "Disney expected an initial payment",
                    "Disney estimated that its first payment would be",
                )
                if self.arithmetic:
                    calc = context["calculations"]["C1"]
                    self.assertEqual((calc["value"], calc["unit"]), ("100", "percent"))
                    item["claims"].append(
                        {
                            "mode": "fact",
                            "text": "Together their holdings represent {{"
                            + self.arithmetic
                            + "}} percent of Hulu.",
                            "citations": [
                                {
                                    "passage": calc["evidence_ids"][0],
                                    "quote": "67% by Disney and 33% by NBCU",
                                }
                            ],
                        }
                    )
                if self.unsupported:
                    # Leave the criticized claim and change an unrelated claim in that same item.
                    same_item = next(v for v in obj["answers"] if v["need"] == "R2")
                    same_item["claims"][1]["text"] = same_item["claims"][1][
                        "text"
                    ].replace(
                        "The final price was still unknown.",
                        "The purchase price remained uncertain.",
                    )
                if self.bad_amount:
                    item["claims"][0]["text"] += " The final price was 99 billion."
            if schema == "RecoveryPatch":
                ids = set(context["editable_items"])
                if self.extra_edit:
                    ids.add("R2")
                obj = {
                    "edits": [
                        {"item": a["need"], "claims": a["claims"]}
                        for a in obj["answers"]
                        if a["need"] in ids
                    ]
                    + [
                        {"item": k, "claims": [v]}
                        for k, v in obj["outlook"].items()
                        if k in ids
                    ]
                }
            if schema == "RecoveryReview":
                item = "R2" if self.wrong_owner else "R1"
                obj["resolutions"] = (
                    []
                    if self.refuse
                    else [
                        {
                            "finding": k,
                            "item": (
                                owner := (
                                    context["prior_findings"][k]["owners"][0]
                                    if self.unsupported
                                    else item
                                )
                            ),
                            "witness": context["item_text"][owner][
                                -1 if self.unsupported and owner == "R2" else 0
                            ],
                        }
                        for k in context["prior_findings"]
                    ]
                )
                if self.duplicate:
                    body["id"] = "fixture-1"
            content["text"] = json.dumps(obj)
            return result

        self.provider.generate = generate

    def plan(self, **options):
        return batch.prepare(
            self.questions, "team", self.ceiling, **(self.options | options)
        )

    def run_all(self, *, approved=".21", credits="5.21"):
        return batch.funded_run(
            self.questions,
            "team",
            self.ceiling,
            self.plan()["registration"],
            Decimal(140),
            Decimal(credits),
            Decimal(approved),
            self.factory,
            root=self.root,
            prior_exposure=lambda: (Decimal(0), Decimal(0)),
            **self.options,
        )

    def export(self):
        with patch.object(
            batch, "validate_file", return_value={"rows": len(self.rows)}
        ):
            return batch.export(
                self.questions,
                "team",
                self.ceiling,
                self.base / "export",
                root=self.root,
                **self.options,
            )

    def load(self, path):
        return json.loads(path.read_bytes())

    def test_recovery_uses_the_exact_merged_draft_after_append_only_revision(self):
        self.partial_patch = True
        self.assertEqual(self.run_all()["released"], 2)
        parent = self.load(self.first_case / "team/result.json")
        child = self.load(self.child / "result.json")
        self.assertEqual(parent["state"], "withheld")
        self.assertEqual(child["state"], "complete")
        for memo in (parent["memo"], child["memo"]):
            self.assertIn("The final price was still unknown.", memo)
            self.assertIn("27.5", memo)
        before = self.provider.generated
        self.assertEqual(self.run_all()["released"], 2)
        self.assertEqual(self.provider.generated, before)

    def test_frozen_option_releases_one_reviewed_child_and_accounts_for_both(self):
        self.assertNotEqual(
            self.plan()["registration"],
            self.plan(recover_withheld=False)["registration"],
        )
        with self.assertRaisesRegex(ValueError, "funding"):
            self.run_all(approved=".20")
        self.factory.assert_not_called()
        final = self.run_all()
        self.assertEqual(final["released"], 2)
        original = self.load(self.first_case / "team/result.json")
        recovered = self.load(self.child / "result.json")
        self.assertEqual(
            (original["state"], recovered["state"]), ("withheld", "complete")
        )
        self.assertNotEqual(original["memo_sha256"], recovered["memo_sha256"])
        self.assertEqual(
            recovered["memo_sha256"], recovered["history"][-1]["reviewed_sha256"]
        )
        self.assertEqual(original["evidence"], recovered["evidence"])
        first = self.load(self.first_case / "team/run.json")
        child = self.load(self.child / "run.json")
        second = self.load(self.root / self.rows[1]["task_id"] / "team/run.json")
        cost = lambda r: Decimal(r["estimated_model_cost_usd"])
        self.assertEqual(
            Decimal(child["budget_usd"]), Decimal(first["budget_usd"]) - cost(first)
        )
        self.assertEqual(
            Decimal(second["ticket"]["previous_settled_usd"]), cost(first) + cost(child)
        )
        self.assertEqual(
            Decimal(final["settled_usd"]), cost(first) + cost(child) + cost(second)
        )
        self.assertLessEqual(
            cost(first) + cost(child),
            self.options["pool_usd"] - self.options["unstarted_floor_usd"],
        )
        self.assertEqual(self.events.count((True, "RecoveryPatch")), 1)
        self.assertEqual(self.events.count((True, "RecoveryReview")), 1)
        self.factory.side_effect = AssertionError("transport while replaying")
        self.assertEqual(self.run_all(approved="0", credits="0"), final)
        self.export()
        audit = self.load(self.base / "export/audit.json")
        reports = [
            json.loads(line)
            for line in (self.base / "export/answers.jsonl").read_text().splitlines()
        ]
        self.assertEqual(reports[0]["num_docs_retrieved"], 1)
        self.assertEqual(reports[0]["report"], recovered["memo"])
        self.assertEqual(
            reports[0]["elapsed_s"], (child["elapsed_ms"] + first["elapsed_ms"]) / 1000
        )
        self.assertEqual(audit["provider_generations"], self.provider.generated)
        self.assertEqual(
            [r["state"] for r in audit["assignments"][0]["attempts"]],
            ["withheld", "complete"],
        )
        self.assertEqual(audit["assignments"][0]["selected_attempt"], "recovery")
        self.assertEqual(audit["assignments"][1]["selected_attempt"], "primary")

    def test_changed_recovery_cannot_release_without_a_new_witnessed_resolution(self):
        self.refuse = True
        self.assert_persisted_stop("withheld")
        self.assertEqual(self.events.count((True, "RecoveryReview")), 1)

    def test_writer_cannot_change_an_untouched_item(self):
        self.extra_edit = True
        self.assert_persisted_stop("failed")
        self.assertNotIn((True, "RecoveryReview"), self.events)

    def test_existing_calculation_cannot_be_removed_or_reassigned(self):
        from evaluations.financegym_v2 import batch_recovery as repair
        from evaluations.financegym_v2 import workflow as w

        quote = {"passage": "P1", "quote": "observed source value"}
        original = w.Draft(
            answers=[
                w.Answer(
                    need="R1",
                    claims=[
                        w.Claim(
                            mode="fact",
                            text="Computed margin is {{C1}} percent.",
                            citations=[quote],
                        )
                    ],
                ),
                w.Answer(
                    need="R2",
                    claims=[
                        w.Claim(
                            mode="fact",
                            text="The operating outlook is conditional.",
                            citations=[quote],
                        )
                    ],
                ),
            ],
            outlook=None,
        )
        plain = original.answers[1].claims[0]
        calculated = original.answers[0].claims[0]
        for item, replacement in [("R1", plain), ("R2", calculated)]:
            edit = repair.RecoveryPatch(
                edits=[repair.ItemEdit(item=item, claims=[replacement])]
            )
            with self.assertRaisesRegex(w.ModelContractError, "remove or reassign"):
                repair.apply_correction(original, edit, {item})
        keep = repair.RecoveryPatch(
            edits=[
                repair.ItemEdit(
                    item="R1",
                    claims=[
                        calculated.model_copy(
                            update={
                                "text": "The revised computed margin is {{C1}} percent."
                            }
                        )
                    ],
                )
            ]
        )
        self.assertEqual(
            repair.apply_correction(original, keep, {"R1"}).answers[1],
            original.answers[1],
        )

    def test_historical_review_usage_controls_preflight_protection(self):
        from evaluations.financegym_v2 import batch_recovery as recovery
        from scripts.sol_provider import MODEL, reservation_cost

        writer, reviewer, held = recovery.allowances(
            {"last_review_input_tokens": 12039, "last_review_output_tokens": 1170}, 1, 1
        )
        self.assertEqual((writer, reviewer), (1100, 1591))
        self.assertEqual(held, reservation_cost(12039 + 1100 + 512, 1591, MODEL))
        self.assertLess(
            held + reservation_cost(12366, writer, MODEL), Decimal("0.0997408")
        )
        _, _, higher = recovery.allowances(
            {"last_review_input_tokens": 15000, "last_review_output_tokens": 1700}, 1, 1
        )
        self.assertGreater(higher, held)

    def test_unrelated_resolution_cannot_clear_original_finding(self):
        self.wrong_owner = True
        self.assert_persisted_stop("withheld")

    def test_identical_withheld_memo_is_never_inherited_as_a_release(self):
        self.unchanged = True
        self.assert_persisted_stop("withheld")
        self.assertNotIn((True, "RecoveryReview"), self.events)

    def test_unsupported_recovery_amount_is_refused_by_compiler(self):
        self.bad_amount = True
        self.assert_persisted_stop("withheld")
        self.assertNotIn((True, "RecoveryReview"), self.events)

    def test_verified_parent_calculation_is_reused_and_formula_exported(self):
        self.arithmetic = "C1"
        self.run_all()
        memo = self.load(self.child / "result.json")["memo"]
        self.assertIn("100 percent", memo)
        self.assertIn("## Checked calculations", memo)
        self.assertIn("67 + 33", memo)
        self.export()

    def test_unchanged_unsupported_claim_cannot_be_laundered_by_changing_its_neighbor(
        self,
    ):
        self.unsupported = True
        self.assert_persisted_stop("withheld")
        reasons = self.load(self.child / "result.json")["reasons"]["unsupported"]
        self.assertIn("is still present verbatim", reasons[-1])

    def test_extra_assignment_directory_cannot_hide_alternate_generation(self):
        self.run_all()
        (self.first_case / "backup-attempt").mkdir()
        self.factory.side_effect = AssertionError("opened provider")
        with self.assertRaisesRegex(ValueError, "Unexpected attempt"):
            self.run_all()
        with self.assertRaisesRegex(ValueError, "Unexpected attempt"):
            self.export()

    def test_new_calculation_id_cannot_borrow_a_different_verified_calculation(self):
        self.arithmetic = "C2"
        self.assert_persisted_stop("withheld")
        self.assertNotIn((True, "RecoveryReview"), self.events)

    def test_reviewer_unaffordable_after_writer_cannot_release_or_redispatch(self):
        count = self.provider.count

        def too_large(prompt):
            return (
                200000
                if prompt["text"]["format"]["name"] == "RecoveryReview"
                else count(prompt)
            )

        with patch.object(self.provider, "count", side_effect=too_large):
            self.assert_persisted_stop("failed")
        child = self.load(self.child / "run.json")
        self.assertGreater(Decimal(child["estimated_model_cost_usd"]), 0)
        self.assertEqual(child["events"][-1], ["skip", "review.recheck"])
        self.assertEqual(self.events.count((True, "RecoveryPatch")), 1)
        self.assertNotIn((True, "RecoveryReview"), self.events)

    def test_edited_parent_or_child_result_does_not_get_accepted_on_export(self):
        self.run_all()
        for path in (self.first_case / "team/result.json", self.child / "result.json"):
            with self.subTest(path=path):
                saved = path.read_bytes()
                edited = json.loads(saved)
                edited["memo"] += " This assertion arrived after review."
                path.write_bytes(batch.json_bytes(edited))
                with self.assertRaisesRegex(ValueError, "result does not match"):
                    self.export()
                self.assertFalse((self.base / "export").exists())
                path.write_bytes(saved)

    def test_resume_finishes_after_one_redraft_with_zero_duplicate_generations(self):
        count = self.provider.count

        def interrupt(prompt):
            if prompt["text"]["format"]["name"] == "RecoveryReview":
                raise OSError("stopped before fresh review")
            return count(prompt)

        with (
            patch.object(self.provider, "count", side_effect=interrupt),
            self.assertRaises(OSError),
        ):
            self.run_all()
        self.assertEqual(self.run_all()["released"], 2)
        self.assertEqual(self.events.count((True, "RecoveryPatch")), 1)
        self.assertEqual(self.events.count((True, "RecoveryReview")), 1)
        self.export()

    def assert_persisted_stop(self, status):
        with self.assertRaisesRegex(ValueError, status):
            self.run_all()
        self.assertFalse((self.root / self.rows[1]["task_id"]).exists())
        self.factory.side_effect = AssertionError("third attempt")
        with self.assertRaisesRegex(ValueError, status):
            self.run_all()
        with self.assertRaises(ValueError):
            self.export()
        self.assertFalse((self.base / "export").exists())

    def test_unaffordable_recovery_preserves_floor_and_never_sends_request(self):
        count = self.provider.count

        def no_funds(prompt):
            return (
                200000
                if "prior_findings" in json.loads(prompt["input"])
                else count(prompt)
            )

        with patch.object(self.provider, "count", side_effect=no_funds):
            self.assert_persisted_stop("failed")
        self.assertFalse(any(recovery for recovery, _ in self.events))
        child = self.load(self.child / "run.json")
        self.assertEqual(child["events"], [["skip", "lead.revise"]])
        self.assertEqual(Decimal(child["estimated_model_cost_usd"]), 0)

    def test_resume_after_paid_redraft_reuses_it_and_refuses_unknown_reviewer_charge(
        self,
    ):
        count = self.provider.count

        def interrupt(prompt):
            if prompt["text"]["format"]["name"] == "RecoveryReview":
                raise OSError("fixture interruption")
            return count(prompt)

        with (
            patch.object(self.provider, "count", side_effect=interrupt),
            self.assertRaises(OSError),
        ):
            self.run_all()
        self.assertEqual(self.events.count((True, "RecoveryPatch")), 1)
        original_generate = self.provider.generate

        def timeout(payload):
            if payload["text"]["format"]["name"] == "RecoveryReview":
                raise TimeoutError("ambiguous charge")
            return original_generate(payload)

        with (
            patch.object(self.provider, "generate", side_effect=timeout),
            self.assertRaises(TimeoutError),
        ):
            self.run_all()
        self.assertEqual(self.events.count((True, "RecoveryPatch")), 1)
        self.factory.side_effect = AssertionError("rebilled unknown dispatch")
        with self.assertRaisesRegex(ValueError, "Unconfirmed provider dispatch"):
            self.run_all()

    def test_lost_recovery_and_cross_attempt_duplicate_provider_identity_fail_closed(
        self,
    ):
        self.duplicate = True
        with self.assertRaisesRegex(ValueError, "receipt was reused"):
            self.run_all()
        self.factory.side_effect = AssertionError("spent despite inconsistent receipt")
        with self.assertRaisesRegex(ValueError, "receipt was reused"):
            self.run_all()
        self.child.rename(self.base / "lost")
        with self.assertRaisesRegex(
            ValueError, "Restore the original recovery checkpoint"
        ):
            self.run_all()

    def test_unregistered_or_orphan_child_is_rejected_before_provider(self):
        self.root.mkdir()
        (self.root / "registration.json").write_bytes(batch.json_bytes(self.plan()))
        self.child.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "no eligible verified primary"):
            self.run_all()
        self.factory.assert_not_called()
