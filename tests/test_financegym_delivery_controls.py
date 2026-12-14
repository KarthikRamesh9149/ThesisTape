"""Limit faults, transcript integrity, scoped citations and decision routing."""

import json
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from evaluations.financegym_v2 import (
    batch,
    checkpoint,
    decision_leads,
    forecast_budget,
    model_meter,
)
from evaluations.financegym_v2 import (
    workflow as w,
)
from evaluations.financegym_v2.dispatch_trace import Meter
from evaluations.financegym_v2.evaluator import contract_demo
from scripts.disney_hulu_case import CaseError
from scripts.run_checkpoint import receipt_path
from tests import test_financegym_v2 as fixtures


class Funding(TestCase):
    def test_cap_counts_every_assignment_and_cannot_be_overridden(self):
        plan = {"maximum_usd": "100", "assignments": [{}] * 400}
        self.assertEqual(batch.benchmark_budget(plan, D(150)), D(100))
        self.assertEqual(batch.benchmark_budget(plan, D(82)), D(82))
        for bad in ("100.00001", "-1", "0", "NaN", "Infinity"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                batch.benchmark_budget({**plan, "maximum_usd": bad}, D(999))
        with self.assertRaises(ValueError):
            batch.benchmark_budget(plan, D("NaN"))

    def test_format_replacement_uses_only_remaining_funds_after_protection(self):
        ticket = {"arm": "adaptive"}

        def grant(amount):
            return model_meter.funded_limit(
                "review.initial.format",
                model_meter.ASTRA_63,
                1000,
                D(amount),
                2700,
                ticket=ticket,
            )

        self.assertEqual(grant(".050"), 1000)
        # Returning the original request means reserve() must decline it.
        below = grant(".045")
        self.assertEqual(below, 2700)
        with self.assertRaises(w.BudgetExhausted):
            model_meter.reserve(
                1000, D(".045"), max_output_tokens=below, model=model_meter.ASTRA_63
            )

    def test_pool_never_borrows_from_next_question(self):
        plan = {
            "budget_policy": "sequential-pool-v1",
            "maximum_usd": "87.80",
            "unstarted_floor_usd": ".20",
        }
        template = {"maximum_case_usd": ".65"}
        ticket = batch.allocated_ticket(plan, template, 1, D("87.35"))
        self.assertEqual(D(ticket["cap_usd"]), D(".25"))
        with self.assertRaises(CaseError):
            batch.allocated_ticket(plan, template, 1, D("87.41"))


class LimitTests(TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.folder = Path(td.name) / "adaptive"
        self.task, self.docs = contract_demo.case()
        self.ticket = {
            "arm": "adaptive",
            "question": self.task.question,
            "case": "contract",
            "cutoff": self.task.cutoff,
            "cap_usd": ".85",
            "registration": "offline-only",
        }
        cfg = checkpoint.configuration(self.ticket, self.docs)
        self.provider = fixtures.MeteredPilotTests().provider()
        self.meter = Meter(
            self.folder, batch.new_record(cfg, self.folder, D(".85")), self.provider
        )

    def interrupt(self, name, reason="max_output_tokens", always=False):
        generate = self.provider.generate
        self.stages = []

        def generate_with_limit(payload):
            response = generate(payload)
            stage = payload["text"]["format"]["name"]
            if stage == name and (always or stage not in self.stages):
                body = response.body
                body.update(status="incomplete", incomplete_details={"reason": reason})
                body["output"][0]["content"][0]["text"] = "NEVER INCLUDE PARTIAL TEXT"
                usage = body["usage"]
                usage.update(
                    output_tokens=payload["max_output_tokens"],
                    total_tokens=usage["input_tokens"] + payload["max_output_tokens"],
                )
            self.stages.append(stage)
            return response

        self.provider.generate = generate_with_limit

    def perform(self, meter=None):
        return w.research(
            self.task, lambda *_: self.docs, meter or self.meter, arm="adaptive"
        )

    def restored(self):
        rec = checkpoint.saved_record(self.folder, self.ticket)
        return Meter(self.folder, rec, self.provider, continuing=True)

    def test_forecast_limit_is_counted_once_and_every_released_claim_is_reviewed(self):
        self.interrupt("FocusedOutlookNotes")
        result = self.perform()
        self.assertEqual(self.stages.count("FocusedOutlookNotes"), 1)
        self.assertTrue(result["routing"]["forecast_truncated"])
        self.assertNotIn("skipped_for_cost", result["routing"])
        self.assertEqual(result["forecast_handoff"], {"forwarded": 0, "proposed": 0})
        self.assertIn("## Outlook", w.release(result))
        self.assertNotIn("NEVER INCLUDE", str(self.meter.record))
        self.assertEqual(self.stages[-1], "Review")
        _, cost = checkpoint.finish(self.meter, result)
        charge = self.meter.record["calls"]["forecast.analyze"]
        self.assertGreater(cost, D(charge["estimated_model_cost_usd"]))
        self.assertGreater(D(charge["estimated_model_cost_usd"]), 0)
        before = len(self.stages)
        restored = self.restored()
        self.assertEqual(checkpoint.inspect(restored), (result, cost, None))
        self.assertEqual(checkpoint.replay(restored.record, self.docs, result), result)
        self.assertEqual(self.perform(restored), result)
        self.assertEqual(len(self.stages), before)
        charge["provider"]["incomplete_details"]["reason"] = "content_filter"
        with self.assertRaises(CaseError):
            model_meter.verify_ledger(self.meter.record)
        p = receipt_path(self.folder, "forecast.analyze")
        data = json.loads(p.read_bytes())
        data["receipt"]["output"] = "injected"
        p.write_text(json.dumps(data))
        with self.assertRaises(CaseError):
            self.restored().restore()

    def test_settled_truncation_requires_receipt_verification_before_resume(self):
        self.interrupt("FocusedOutlookNotes")
        count = self.provider.count

        def stop_after(prompt):
            if prompt["text"]["format"]["name"] == "Draft":
                raise CaseError("Count interrupted")
            return count(prompt)

        self.provider.count = stop_after
        with self.assertRaisesRegex(CaseError, "Count interrupted"):
            self.perform()
        self.assertIsNone(
            checkpoint.billed_output_failure(self.folder, self.meter.record)
        )
        self.provider.count = count
        restored = self.restored()
        with self.assertRaisesRegex(CaseError, "Reconcile saved"):
            self.perform(restored)
        restored.restore()
        self.assertEqual(self.perform(restored)["state"], "complete")
        self.assertEqual(self.stages.count("FocusedOutlookNotes"), 1)
        self.assertEqual(self.stages.count("Draft"), 1)

    def test_truncated_mandatory_draft_has_distinct_charged_replacement(self):
        self.interrupt("Draft")
        result = self.perform()
        self.assertEqual(result["state"], "complete")
        self.assertEqual(self.stages.count("Draft"), 2)
        calls = self.meter.record["calls"]
        self.assertNotEqual(
            calls["lead.memo"]["request_sha256"],
            calls["lead.memo.format"]["request_sha256"],
        )
        checkpoint.finish(self.meter, result)
        restored = self.restored()
        restored.restore()
        self.assertEqual(checkpoint.replay(restored.record, self.docs, result), result)
        self.assertEqual(self.stages[-1], "Review")

    def test_discard_marker_cannot_replace_a_missing_request_id(self):
        self.interrupt("FocusedOutlookNotes")
        generate = self.provider.generate

        def missing_id(payload):
            value = generate(payload)
            if value.body["status"] == "incomplete":
                return type(value)(value.body, None, value.elapsed_ms)
            return value

        self.provider.generate = missing_id
        with self.assertRaises(CaseError):
            self.perform()
        self.meter.record["calls"]["forecast.analyze"]["discarded"] = (
            "max_output_tokens"
        )
        self.meter.save()
        with self.assertRaises(CaseError):
            self.restored().restore()

    def test_truncated_reviewer_cannot_approve_a_report(self):
        self.interrupt("Review", always=True)
        with self.assertRaises(CaseError):
            self.perform()
        self.assertEqual(self.stages.count("Review"), 2)
        self.assertIn(
            "incomplete",
            checkpoint.billed_output_failure(self.folder, self.meter.record),
        )
        self.assertFalse((self.folder / "result.json").exists())

    def test_refusal_or_ambiguous_response_never_continues(self):
        self.interrupt("FocusedOutlookNotes", reason="content_filter")
        with self.assertRaises(CaseError):
            self.perform()
        self.assertNotIn("Draft", self.stages)
        self.assertNotIn("discarded", self.meter.record["calls"]["forecast.analyze"])


class EvidenceChecks(TestCase):
    def test_only_one_verbatim_match_in_the_same_edition(self):
        quote = "The issuer reported sales of $50 million for the quarter."
        row = {
            "edition": "https://example.org/a",
            "available": "2024-06-01",
            "publisher": "issuer",
            "url": "https://example.org/a",
            "locator": "body",
            "proof": {"locator": "body"},
            "kind": "sec_filing",
        }
        passages = {
            "P1": dict(row, text="Expenses were steady."),
            "P2": dict(row, text=quote),
        }
        task = w.Task("What were sales?", "2024-06-02")
        claim = w.Claim(
            text="The issuer reported sales of {{P1|$50 million}} for the quarter.",
            mode="fact",
            citations=[w.core.Ref(passage="P1", quote=quote)],
        )
        checked = w.compile_claim(claim, task, passages, {})
        self.assertEqual(checked["pids"], ["P2"])
        self.assertEqual(claim.citations[0].passage, "P1")
        for change in (
            {"edition": "different"},
            {"publisher": "another issuer"},
            {"available": "2024-06-03"},
            {"text": quote + quote},
            {"text": quote.replace("$50", "$51")},
            {"text": "missing", "title": quote},
        ):
            with (
                self.subTest(change=change),
                self.assertRaises((ValueError, CaseError)),
            ):
                w.compile_claim(
                    claim, task, dict(passages, P2={**passages["P2"], **change}), {}
                )
        with self.assertRaises((ValueError, CaseError)):
            w.compile_claim(claim, task, {**passages, "P3": passages["P2"]}, {})

    def test_exact_fiscal_period_is_a_label_not_a_quantity(self):
        q = w.Task("How credible is the fiscal 2022 revenue outlook?", "2022-06-12")
        witness = "The forecast assumes no further decline in orders."
        page = {
            "P1": {
                "text": witness,
                "url": "https://example.org/a",
                "locator": "a",
                "proof": {"locator": "a"},
            }
        }
        claim = w.Claim(
            mode="interpretation",
            text="The {{Q|fiscal 2022}} outlook is fragile if orders fall.",
            citations=[w.core.Ref(passage="P1", quote=witness)],
        )
        self.assertIn(
            "fiscal 2022 outlook", w.compile_claim(claim, q, page, {})["text"]
        )
        for value in ("calendar 2022", "fiscal 2023", "fiscal 2022 million"):
            with self.subTest(value=value), self.assertRaises((ValueError, CaseError)):
                w.compile_claim(
                    claim.model_copy(
                        update={"text": claim.text.replace("fiscal 2022", value)}
                    ),
                    q,
                    page,
                    {},
                )

    def test_first_monthly_estimate_is_a_dated_question_horizon(self):
        q = "Will the first ONS estimate for March indicate growth?"
        self.assertTrue(
            w.named_decision(
                "Test against the first ONS retail sales estimate for March.", q
            )
        )
        for text in (
            "An estimate for March",
            "The first estimate for May",
            "The first estimate for March 2028",
            "The first estimate for today",
        ):
            self.assertFalse(w.named_decision(text, q))

    def test_deadline_is_distinct_from_eventual_approval(self):
        q = "Will the acquisition close by 30 June 2025?"
        for text in [
            "A close is unranked. A likely approval is possible.",
            "Neither a close next June nor a miss is better supported. I would favour a close if timing permits.",
            "I favour eventual approval.",
            "Neither deadline outcome leads. A close would be favored if all approvals arrive.",
            "The two paths look equally likely.",
            "Use an on-time close as a planning case.",
            "Approval is possible if the votes clear.",
        ]:
            self.assertTrue(
                decision_leads.timing_review(q, {"base_case": [{"text": text}]})
            )
        for text in [
            "I favour a close before the deadline because the vote passed.",
            "I would lean toward missing the deadline given the unresolved injunction.",
        ]:
            self.assertFalse(
                decision_leads.timing_review(q, {"base_case": [{"text": text}]})
            )
        self.assertFalse(
            decision_leads.timing_review(
                "Will sales increase next year?",
                {"base_case": [{"text": "Sales might increase."}]},
            )
        )

    def test_trade_balance_uses_real_signals_not_only_an_arithmetic_threshold(self):
        q = "Will the next release show a merchandise trade surplus?"
        focus = decision_leads.forecast_focus(q)
        self.assertIn("threshold", focus)
        self.assertIn("more or less plausible", focus)
        self.assertFalse(decision_leads.forecast_focus("What is the trade balance?"))
        self.assertFalse(
            decision_leads.forecast_focus("Will a trader close the balance?")
        )
        rows = {
            f"P{i}": {
                "text": "Exports forecast in the trade release.",
                "edition": "a",
                "kind": "publisher_pdf",
            }
            for i in range(1, 19)
        }
        rows["P18"]["text"] = "A temporary interruption affected shipments."
        ctx = {
            "question": q,
            "cutoff": "2023-11-02",
            "needs": {},
            "passages": rows,
            "decision_to_assess": focus,
            "paired_readings_to_check_if_material": {
                "Reversal risk": ["P18"],
                "Unknown": ["P22"],
            },
        }
        packed = forecast_budget.specialist_packet(ctx)
        self.assertEqual(packed["passages"]["P18"], rows["P18"])
        self.assertNotIn("P22", packed["passages"])
        self.assertEqual(packed["decision_to_assess"], focus)
        self.assertLess(len(packed["passages"]), len(rows))

    def test_specialist_keeps_counters_and_dependencies_without_changing_writer_input(
        self,
    ):
        rows = {
            f"P{i}": {
                "text": "Sales rose 5% on strong demand.",
                "edition": "a",
                "kind": "sec_filing",
            }
            for i in range(18)
        }
        rows["P15"]["text"] = "However, orders were cancelled."
        rows["P16"]["text"] = "Gross profit was $1 million."
        rows["P17"]["text"] = "Profit margin was 2%."
        context = {
            "question": "Will sales increase?",
            "cutoff": "2024-01-01",
            "passages": rows,
            "needs": {"R1": {"anchor": "sales", "search": "unused"}},
            "forward_obligations": {"R1": "sales"},
            "calculations": {"C1": {"evidence_ids": ["P16", "P17"]}},
        }
        view = forecast_budget.specialist_packet(context)
        self.assertLess(len(view["passages"]), len(rows))
        self.assertTrue({"P15", "P16", "P17"} <= view["passages"].keys())
        self.assertEqual(len(context["passages"]), 18)
        for pid, row in view["passages"].items():
            self.assertEqual(row, rows[pid])


class ReleaseMonth(TestCase):
    def test_first_estimate_period_never_establishes_a_publication_date_or_number(self):
        task = w.Task(
            "After December 2021, will the first January release show a surplus?",
            "2022-02-01",
        )
        source = "The prior release showed strong exports."
        p = {
            "P1": {
                "text": source,
                "url": "https://example.org/r",
                "available": "2022-01-29",
            }
        }

        def check(text, mode="interpretation"):
            claim = w.Claim(
                text=text, mode=mode, citations=[w.core.Ref(passage="P1", quote=source)]
            )
            return w.compile_claim(claim, task, p, {})["text"]

        for item in [
            "the first {{Q|January 2022}} release",
            "the first release for {{Q|January}}",
            "the first {{Q|January}} release",
        ]:
            self.assertIn("January", check(f"I expect a surplus in {item}."))
        for token in [
            "the first {{Q|January 2021}} release",
            "the first {{Q|March}} release",
            "the first {{Q|January}} million",
            "the first release for {{Q|January}} 15",
            "the first {{Q|January}} release 2025",
            "the revised {{Q|January}} release",
            "a release on {{Q|January}}",
        ]:
            with self.subTest(token=token), self.assertRaises((ValueError, CaseError)):
                check(f"I expect a surplus in {token}.")
        with self.assertRaises((ValueError, CaseError)):
            check("Exports rose in the first {{Q|January}} release.", "fact")
