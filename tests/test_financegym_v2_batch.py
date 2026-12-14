"""Offline coverage for the full-run funding, replay and local export boundaries."""

import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from evaluations.financegym_v2 import batch
from evaluations.financegym_v2.evaluator import contract_demo as demo
from tests import test_financegym_v2 as pilot_fixtures


class BatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.where = self.base / "batch"
        self.questions = self.base / "public.jsonl"
        task, self.passages = demo.case()
        self.case = {
            "task_id": "a" * 24,
            "question": task.question,
            "cutoff": task.cutoff,
        }
        self.rows = [self.case]
        self.addCleanup(patch.stopall)
        patch.object(batch.runner, "tasks", side_effect=lambda path: self.rows).start()
        self.transport = patch(
            "evaluations.financegym_v2.web_session.PublicGateway"
        ).start()
        self.transport.return_value.health = []
        self.transport.return_value.return_value = self.passages
        self.cap = Decimal("0.15")
        self.registration = self.prepare()["registration"]
        self.provider = pilot_fixtures.MeteredPilotTests().provider()
        self.factory = Mock(return_value=self.provider)

    def prepare(self):
        return batch.prepare(self.questions, "team", self.cap)

    def run_batch(self, *, credits="75", approved="0.15", registration=None):
        return batch.funded_run(
            self.questions,
            "team",
            self.cap,
            registration or self.registration,
            Decimal(140),
            Decimal(credits),
            Decimal(approved),
            self.factory,
            root=self.where,
            prior_exposure=lambda: (Decimal(10), Decimal("0.01")),
        )

    def export(self, destination=None):
        return batch.export(
            self.questions,
            "team",
            self.cap,
            destination or self.base / "export",
            root=self.where,
        )

    def test_preparation_funding_and_registration_before_provider_or_gateway(self):
        plan = self.prepare()
        self.assertEqual(plan, batch.prepare(self.questions, "team", Decimal("0.150")))
        self.assertNotEqual(
            plan["registration"],
            batch.prepare(self.questions, "single", self.cap)["registration"],
        )
        with self.assertRaisesRegex(ValueError, "registration"):
            self.run_batch(registration="stale")
        for credits, approved in [("5.15", "0.15"), ("75", "0.14")]:
            with self.assertRaisesRegex(ValueError, "funding"):
                self.run_batch(credits=credits, approved=approved)
        self.assertFalse((self.where / "registration.json").exists())
        self.factory.assert_not_called()
        self.transport.assert_not_called()

    def test_larger_cli_budget_cannot_reset_the_shared_pool_or_spend_the_reserve(self):
        for prior, credits in [
            (batch.screen_spend.PROJECT_LIMIT - Decimal("12.149999"), Decimal(500)),
            (Decimal(149), Decimal("12.149999")),
        ]:
            with (
                self.subTest(prior=prior),
                patch.object(batch, "RUN", self.where),
                patch.object(
                    batch,
                    "current_exposure",
                    return_value=(
                        prior,
                        batch.fresh_spend.RETAINED + batch.astra_spend.RETAINED,
                    ),
                ),
                self.assertRaisesRegex(ValueError, "funding"),
            ):
                batch.funded_run(
                    self.questions,
                    "team",
                    self.cap,
                    self.registration,
                    Decimal(500),
                    credits,
                    Decimal(500),
                    self.factory,
                    root=self.where,
                )
        self.assertFalse((self.where / "registration.json").exists())
        self.factory.assert_not_called()
        self.transport.assert_not_called()

    def test_unknown_hold_blocks_and_known_rejection_consumes_pool_and_credit(self):
        allowance = Decimal(12) + self.cap
        base = batch.screen_spend.PROJECT_LIMIT - allowance
        both = batch.fresh_spend.RETAINED + batch.astra_spend.RETAINED
        for prior, credits, held, reason in (
            (base, Decimal(500), both, "funding"),
            (Decimal(149), allowance, both, "funding"),
            (
                Decimal(149),
                Decimal(500),
                batch.fresh_spend.RETAINED,
                "Unexpected outstanding",
            ),
            (
                Decimal(149),
                Decimal(500),
                batch.astra_spend.FAILED.maximum,
                "Unexpected outstanding",
            ),
            (
                Decimal(149),
                Decimal(500),
                batch.fresh_spend.RETAINED + batch.astra_spend.FAILED.maximum,
                "Unexpected outstanding",
            ),
            (Decimal(149), Decimal(500), Decimal(0), "Unexpected outstanding"),
            (Decimal(149), Decimal(500), Decimal("0.01"), "Unexpected outstanding"),
        ):
            with (
                self.subTest(prior=prior, credits=credits, held=held),
                patch.object(batch, "RUN", self.where),
                patch.object(batch, "current_exposure", return_value=(prior, held)),
                self.assertRaisesRegex(ValueError, reason),
            ):
                batch.funded_run(
                    self.questions,
                    "team",
                    self.cap,
                    self.registration,
                    Decimal(500),
                    credits,
                    Decimal(500),
                    self.factory,
                    root=self.where,
                )
        self.assertFalse((self.where / "registration.json").exists())
        self.factory.assert_not_called()
        self.transport.assert_not_called()

    def test_missing_private_settlement_stops_before_registration_or_provider(self):
        from evaluations.financegym_v2 import provider_settlement

        with (
            patch.object(batch, "RUN", self.where),
            patch.object(provider_settlement, "EVIDENCE", self.base / "missing"),
        ):
            # Use the real spending checks against a temporary one-task fixture.
            with self.assertRaisesRegex(ValueError, "Reconcile the open preparation"):
                batch.funded_run(
                    self.questions,
                    "team",
                    self.cap,
                    self.registration,
                    Decimal(160),
                    Decimal(75),
                    self.cap,
                    self.factory,
                    root=self.where,
                )
            with self.assertRaisesRegex(ValueError, "verified project accounting"):
                self.run_batch()
        self.assertFalse((self.where / "registration.json").exists())
        self.assertFalse((self.where / "started.json").exists())
        self.factory.assert_not_called()
        self.transport.assert_not_called()

    def test_metered_fixture_resume_replay_and_atomic_export(self):
        first = self.run_batch()
        self.assertEqual(first["released"], 1)
        self.assertGreater(Decimal(first["settled_usd"]), 0)
        self.assertEqual(self.provider.generated, 5)
        self.factory.side_effect = AssertionError("Constructed provider during replay")
        self.transport.side_effect = AssertionError("Opened network during replay")
        self.assertEqual(self.run_batch(credits="0", approved="0"), first)
        # This is a one-case transport rehearsal. The production validator requires all 400.
        with self.assertRaisesRegex(ValueError, "400"):
            self.export()
        self.assertFalse((self.base / "export").exists())
        with patch.object(batch, "validate_file", return_value={"rows": 1}):
            summary = self.export()
            output = self.base / "export/answers.jsonl"
            answer = json.loads(output.read_bytes())
            self.assertEqual(summary["provider_generations"], self.provider.generated)
            self.assertEqual(summary["estimated_cost_usd"], first["settled_usd"])
            self.assertEqual(answer["num_docs_retrieved"], 1)
            self.assertEqual(answer["cutoff"], self.case["cutoff"])
            self.assertGreaterEqual(answer["elapsed_s"], 0)
            self.assertIn("](<https://", answer["report"])
            self.assertEqual(summary, self.export())
            with output.open("ab") as stream:
                stream.write(b"\n")
            with self.assertRaisesRegex(ValueError, "different export"):
                self.export()
        self.factory.assert_called_once()
        (receipt,) = (self.where / self.case["task_id"] / "web-team").glob("*.json")
        receipt.write_bytes(receipt.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "receipt changed"):
            self.export(self.base / "tampered")
        self.assertFalse((self.base / "tampered").exists())

    def test_resume_reuses_completed_calls_after_pre_dispatch_interruption(self):
        count = self.provider.count

        def interrupt(payload):
            if payload["text"]["format"]["name"] == "Draft":
                raise OSError("local interruption before reservation")
            return count(payload)

        with (
            patch.object(self.provider, "count", side_effect=interrupt),
            self.assertRaisesRegex(OSError, "before reservation"),
        ):
            self.run_batch()
        before = self.provider.generated
        self.assertGreater(before, 0)
        self.assertLess(before, 5)
        self.assertEqual(self.run_batch()["released"], 1)
        self.assertEqual(self.provider.generated, 5)
        self.assertEqual(self.transport.return_value.call_count, 1)

    def test_missing_started_checkpoint_does_not_rebill_case(self):
        first = self.run_batch()
        self.assertEqual(first["released"], 1)
        case = self.where / self.case["task_id"]
        case.rename(self.base / "moved-case")
        self.factory.side_effect = AssertionError("Regenerated the missing checkpoint")
        with self.assertRaisesRegex(ValueError, "Restore the original checkpoint"):
            self.run_batch()
        with self.assertRaisesRegex(ValueError, "Restore the original checkpoint"):
            self.export()

    def test_cross_assignment_response_identity_collision_is_detected(self):
        self.rows.append({**self.case, "task_id": "b" * 24})
        self.registration = self.prepare()["registration"]
        original = self.provider.generate

        def duplicate_ids(payload):
            if self.provider.generated == 5:
                self.provider.generated = 0
            return original(payload)

        with (
            patch.object(self.provider, "generate", side_effect=duplicate_ids),
            self.assertRaisesRegex(ValueError, "receipt was reused"),
        ):
            self.run_batch(approved="0.30")
        self.factory.side_effect = AssertionError(
            "Opened provider despite duplicate receipts"
        )
        with self.assertRaisesRegex(ValueError, "receipt was reused"):
            self.run_batch(approved="0.30")
        with self.assertRaisesRegex(ValueError, "receipt was reused"):
            self.export()
        self.assertFalse((self.base / "export").exists())

    def test_incomplete_release_or_ambiguous_charge_cannot_redispatch_or_export(self):
        self.provider.generate = Mock(
            side_effect=TimeoutError("simulated ambiguous charge")
        )
        with self.assertRaises(TimeoutError):
            self.run_batch()
        self.factory.side_effect = AssertionError(
            "Reopened provider for unresolved charge"
        )
        for op in (self.run_batch, self.export):
            with self.assertRaisesRegex(ValueError, r"Unconfirmed provider dispatch"):
                op()
        self.assertFalse((self.base / "export").exists())

    def test_withheld_result_stops_before_funding_next_case(self):
        # Both synthetic identifiers exercise a multi-row stopping boundary using a single fixture question.
        self.rows.append({**self.case, "task_id": "b" * 24})
        self.registration = self.prepare()["registration"]
        self.transport.return_value.return_value = []
        with self.assertRaisesRegex(ValueError, "withheld"):
            self.run_batch(approved="0.30")
        self.assertFalse((self.where / self.rows[1]["task_id"]).exists())
        self.factory.side_effect = AssertionError(
            "Terminal failure cannot be silently retried"
        )
        with self.assertRaisesRegex(ValueError, "withheld"):
            self.run_batch(approved="0.30")
        with self.assertRaisesRegex(ValueError, "No reviewed complete report"):
            self.export()
        self.assertFalse((self.base / "export").exists())

    def test_submission_schema_preserves_native_links_and_refuses_incomplete_or_reordered_rows(
        self,
    ):
        self.rows[:] = [
            {
                "task_id": f"{i:024x}",
                "question": f"Original question {i}?",
                "cutoff": "2020-02-20",
            }
            for i in range(400)
        ]
        answers = [
            {
                "question": row["question"],
                "cutoff": row["cutoff"],
                "report": "A sentence. [Source](<https://example.com/a_(b)>)",
                "elapsed_s": 0.125,
                "num_docs_retrieved": 1,
            }
            for row in self.rows
        ]
        answers[-1]["report"] = "A sentence. [Source](https://example.com/a)"
        path = self.base / "answers.jsonl"

        def save():
            path.write_text("".join(json.dumps(a) + "\n" for a in answers))

        save()
        self.assertEqual(batch.validate_file(self.questions, path)["rows"], 400)
        answers[-1], answers[-2] = answers[-2], answers[-1]
        save()
        with self.assertRaisesRegex(ValueError, "Invalid full-run report"):
            batch.validate_file(self.questions, path)
        answers.pop()
        save()
        with self.assertRaisesRegex(ValueError, "400 reports"):
            batch.validate_file(self.questions, path)

    def three_case_pool(self):
        self.rows.extend([{**self.case, "task_id": key * 24} for key in ("b", "c")])
        self.cap = Decimal("0.07")
        return {"pool_usd": Decimal("0.07"), "unstarted_floor_usd": Decimal("0.01")}

    def launch_pool(self, policy, *, approved="0.07", credits="5.07"):
        registered = batch.prepare(self.questions, "team", self.cap, **policy)
        return batch.funded_run(
            self.questions,
            "team",
            self.cap,
            registered["registration"],
            Decimal(140),
            Decimal(credits),
            Decimal(approved),
            self.factory,
            root=self.where,
            prior_exposure=lambda: (Decimal(10), Decimal(0)),
            **policy,
        )

    def test_pooled_registration_and_funding_deny_before_provider(self):
        policy = self.three_case_pool()
        for pool, floor in [
            (None, Decimal("0.01")),
            (Decimal("0.07"), None),
            (Decimal("0.02"), Decimal("0.01")),
            (Decimal("0.22"), Decimal("0.01")),
            (Decimal("NaN"), Decimal("0.01")),
        ]:
            with self.subTest(pool=pool, floor=floor), self.assertRaises(ValueError):
                batch.prepare(
                    self.questions,
                    "team",
                    self.cap,
                    pool_usd=pool,
                    unstarted_floor_usd=floor,
                )
        for approved, credits in [("0.069", "5.07"), ("0.07", "5.069")]:
            with self.assertRaisesRegex(ValueError, "funding"):
                self.launch_pool(policy, approved=approved, credits=credits)
        self.factory.assert_not_called()
        self.transport.assert_not_called()
        self.assertFalse((self.where / "registration.json").exists())
        flat = self.prepare()["registration"]
        pooled = batch.prepare(self.questions, "team", self.cap, **policy)
        self.assertNotEqual(flat, pooled["registration"])
        self.assertNotIn("cap_usd", pooled["assignments"][0])

    def test_pooled_tickets_resume_from_actual_settlement_and_export(self):
        from evaluations.financegym_v2.evaluator.pilot_cost import commitments

        policy = self.three_case_pool()
        original_count = self.provider.count

        def interrupt_second(payload):
            if (
                self.provider.generated > 5
                and payload["text"]["format"]["name"] == "Draft"
            ):
                raise OSError("paused mid second case")
            return original_count(payload)

        with (
            patch.object(self.provider, "count", side_effect=interrupt_second),
            self.assertRaisesRegex(OSError, "paused"),
        ):
            self.launch_pool(policy)
        self.assertGreater(self.provider.generated, 5)
        first = json.loads(
            (self.where / self.rows[0]["task_id"] / "team/run.json").read_bytes()
        )
        middle_path = self.where / self.rows[1]["task_id"] / "team/run.json"
        middle_ticket = json.loads(middle_path.read_bytes())["ticket"]
        first_cost = Decimal(first["estimated_model_cost_usd"])
        self.assertEqual(Decimal(first["budget_usd"]), Decimal("0.05"))
        self.assertGreater(max(commitments(first).values()), policy["pool_usd"] / 3)
        self.assertLess(first_cost, max(commitments(first).values()))
        self.assertEqual(
            Decimal(middle_ticket["cap_usd"]),
            policy["pool_usd"] - first_cost - policy["unstarted_floor_usd"],
        )
        done = self.launch_pool(policy)
        self.assertEqual((done["released"], self.provider.generated), (3, 15))
        self.assertEqual(middle_ticket, json.loads(middle_path.read_bytes())["ticket"])
        self.factory.side_effect = AssertionError(
            "Opened paid provider for a completed pooled journal"
        )
        self.transport.side_effect = AssertionError(
            "Opened network while replaying pooled run"
        )
        self.assertEqual(done, self.launch_pool(policy, approved="0", credits="0"))
        with patch.object(batch, "validate_file", return_value={"rows": 3}):
            dest = self.base / "pool-export"
            batch.export(
                self.questions, "team", self.cap, dest, root=self.where, **policy
            )
            audit = json.loads((dest / "audit.json").read_bytes())
        total = Decimal(0)
        for index, row in enumerate(audit["assignments"]):
            self.assertEqual(Decimal(row["previous_settled_usd"]), total)
            hold = (2 - index) * policy["unstarted_floor_usd"]
            self.assertEqual(Decimal(row["unstarted_reserve_usd"]), hold)
            self.assertLessEqual(
                total + Decimal(row["cap_usd"]) + hold, policy["pool_usd"]
            )
            total += Decimal(row["estimated_cost_usd"])
        self.assertEqual(total, Decimal(done["settled_usd"]))

    def test_pooled_out_of_order_or_lost_predecessor_blocks_transport(self):
        policy = self.three_case_pool()
        self.launch_pool(policy)
        case = self.where / self.rows[0]["task_id"]
        case.rename(self.base / "missing-case")
        self.factory.side_effect = AssertionError(
            "Dispatched after losing a settled preceding case"
        )
        with self.assertRaisesRegex(ValueError, "Restore the original checkpoint"):
            self.launch_pool(policy)
        # Even losing the same row from the begun journal cannot conceal later recorded cases.
        path = self.where / "started.json"
        entries = json.loads(path.read_bytes())
        del entries[self.rows[0]["task_id"]]
        path.write_text(json.dumps(entries))
        with self.assertRaisesRegex(ValueError, "missing a completed predecessor"):
            self.launch_pool(policy)

    def test_unsettled_pooled_dispatch_stops_all_new_spend(self):
        policy = self.three_case_pool()
        self.provider.generate = Mock(
            side_effect=TimeoutError("simulated ambiguous dispatch")
        )
        with self.assertRaises(TimeoutError):
            self.launch_pool(policy)
        self.factory.side_effect = AssertionError(
            "Opened provider before settling the active ticket"
        )
        with self.assertRaisesRegex(ValueError, "Unconfirmed provider dispatch"):
            self.launch_pool(policy)
        self.assertFalse((self.where / self.rows[1]["task_id"]).exists())

    def test_worst_case_spend_hits_pool_exactly_and_preserves_every_future_floor(self):
        policy = self.three_case_pool()
        plan = batch.prepare(self.questions, "team", self.cap, **policy)
        paid = Decimal(0)
        for index, template in enumerate(plan["assignments"]):
            left = len(plan["assignments"]) - index - 1
            row = batch.allocated_ticket(plan, template, left, paid)
            cap = Decimal(row["cap_usd"])
            self.assertGreaterEqual(cap, policy["unstarted_floor_usd"])
            self.assertLessEqual(
                paid + cap + left * policy["unstarted_floor_usd"], policy["pool_usd"]
            )
            paid += cap
        self.assertEqual(paid, policy["pool_usd"])

    def test_measured_pilot_budget_replay_keeps_independent_release_outcomes(self):
        self.rows[:] = [{**self.case, "task_id": f"{i:024x}"} for i in range(400)]
        flat = batch.replay_pilot_budget(self.questions, "team", Decimal("0.15"))
        pooled = batch.replay_pilot_budget(
            self.questions,
            "team",
            Decimal("0.25"),
            pool_usd=Decimal(70),
            unstarted_floor_usd=Decimal("0.15"),
        )
        self.assertEqual(
            (
                flat["recorded_sequences_that_fit"],
                pooled["recorded_sequences_that_fit"],
            ),
            (0, 4),
        )
        self.assertEqual(pooled["observed_released_reports"], 1)
        self.assertEqual(Decimal(pooled["observed_settled_usd"]), Decimal("0.5864543"))
        constrained = batch.replay_pilot_budget(
            self.questions,
            "team",
            Decimal("0.25"),
            pool_usd=Decimal(60),
            unstarted_floor_usd=Decimal("0.15"),
        )
        self.assertEqual(len(constrained["cases"]), 4)
        self.assertIsNone(constrained["cases"][1]["effective_cap_usd"])
        self.factory.assert_not_called()
        self.transport.assert_not_called()

    def test_project_accounts_include_outstanding_and_settled_v1_v2(self):
        with (
            patch(
                "evaluations.financegym.spend.report",
                return_value={"settled_estimate_usd": "8", "outstanding_usd": "1"},
            ),
            patch(
                "evaluations.financegym_v2.test_spend.report",
                return_value={"settled_estimate_usd": "2", "outstanding_usd": "0.5"},
            ),
        ):
            from evaluations.financegym_v2 import development_spend

            extra = Decimal(development_spend.report()["settled_estimate_usd"])
            self.assertEqual(
                batch._prior_exposure(),
                (Decimal("13.4340723") + extra, Decimal("1.501302125")),
            )
