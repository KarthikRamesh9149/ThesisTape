"""Regression checks for evidence handoff and independent correction review."""

import json
import unittest
from dataclasses import replace

from evaluations.financegym_v2 import batch_recovery as repair
from evaluations.financegym_v2 import forecast_budget as forecast
from evaluations.financegym_v2 import workflow as w
from evaluations.financegym_v2.evidence import Passage


class CorrectionTests(unittest.TestCase):
    def setUp(self):
        self.original = "Described demand was stable."
        self.change = "Order growth accelerated to 4.2%."
        self.context = {"R1": [self.original], "R2": ["Revenue was flat."]}
        self.current = {
            "R1": [self.original, self.original + " " + self.change],
            "R2": ["Unit volume rose as prices fell."],
        }
        self.findings = {"F1": {"owners": ["R1"]}, "F2": {"owners": ["R1", "R2"]}}
        self.options = repair.changed_claims(self.current, self.context, self.findings)

    def decide(self, picks):
        return repair.read_selection(
            json.dumps(
                {
                    "checks": [],
                    "unsupported_claims": [],
                    "missed_question_parts": [],
                    "resolutions": picks,
                }
            ),
            self.options,
        )

    def test_only_new_sentences_are_offered_as_evidence(self):
        self.assertEqual(self.options["F1"], {"R1.2.2": ("R1", self.change)})
        chosen = self.decide({"F1": ["R1.2.2"], "F2": ["R2.1.1"]})
        self.assertEqual(chosen.resolutions[0].witness, self.change)
        self.assertEqual(chosen.resolutions[1].item, "R2")
        self.assertFalse(self.decide({"F1": [], "F2": []}).resolutions)
        for selection in [
            {"F1": ["R1.2.1"], "F2": []},
            {"F1": ["R2.1.1"], "F2": []},
            {"F1": ["R1.1.1"], "F2": []},
            {"F1": []},
            {"F1": [], "F2": [], "F3": []},
            {"F1": [], "F2": "R2.1.1"},
        ]:
            with (
                self.subTest(selection=selection),
                self.assertRaises(w.ModelContractError),
            ):
                self.decide(selection)

    def test_one_owner_per_finding_in_schema_and_replay(self):
        prompt = w.typed_prompt(w.ASTRA_63, "Review", {}, repair.RecoveryReview)
        repair.constrain_review(prompt, self.context, self.findings)
        repair.select_changes(prompt, self.options)
        schema = prompt["text"]["format"]["schema"]["properties"]["resolutions"]
        self.assertEqual(schema["required"], ["F1", "F2"])
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(schema["properties"]["F1"]["items"]["enum"], ["R1.2.2"])
        self.assertEqual(
            [g["items"]["enum"] for g in schema["properties"]["F2"]["anyOf"]],
            [["R1.2.2"], ["R2.1.1"]],
        )
        for invalid in (["R2.1.1", "R1.2.2"], ["R2.1.1", "R2.1.1"]):
            marks = self.decide({"F1": [], "F2": invalid})
            seen = {}
            with self.assertRaises(w.ModelContractError):
                for r in marks.resolutions:
                    repair.note_resolution(self.findings, r, seen)

    def test_no_evidence_for_unchanged_paragraph(self):
        options = repair.changed_claims(self.context, self.context, self.findings)
        self.assertEqual(options, {"F1": {}, "F2": {}})
        p = w.typed_prompt(w.ASTRA_63, "Review", {}, repair.RecoveryReview)
        with self.assertRaises(w.ModelContractError):
            repair.select_changes(p, options)

    def test_mixed_patch_holds_each_outlook_field_to_a_single_claim(self):
        keys = {"R1", "mechanism", "horizon"}
        prompt = w.typed_prompt(w.MODEL, "", {}, repair.RecoveryPatch)
        repair.constrain_mixed_patch(prompt, keys)
        shape = prompt["text"]["format"]["schema"]["properties"]["edits"]
        self.assertEqual(set(shape["required"]), keys)
        self.assertFalse(shape["additionalProperties"])
        props = shape["properties"]
        self.assertEqual(props["R1"]["maxItems"], 4)
        self.assertEqual(props["mechanism"]["maxItems"], 1)
        entry = {
            "mode": "conditional",
            "text": "Sales could increase if costs stay level.",
            "citations": [{"passage": "P1", "quote": "Reported sales increased."}],
        }
        raw = {"edits": {"R1": [entry, entry], "mechanism": [entry], "horizon": []}}
        patch = repair.read_mixed_patch(json.dumps(raw), keys)
        self.assertEqual([e.item for e in patch.edits], ["R1", "mechanism"])
        self.assertIsNone(
            repair.read_mixed_patch(json.dumps({"edits": {k: [] for k in keys}}), keys)
        )
        for bad in ({"horizon": [entry, entry]}, {"R2": [entry]}, {"R1": None}):
            with self.assertRaises(w.ModelContractError):
                repair.read_mixed_patch(json.dumps({"edits": raw["edits"] | bad}), keys)

    def test_recovery_uses_exact_excluded_item_and_still_requires_direct_coverage(self):
        old = {
            "excluded_draft_errors": {"R1": ["Supplementary figure unsupported."]},
            "review": {"checks": [{"item": "R1", "grade": "partial"}]},
        }
        needs = {"R1": {}, "R2": {}}
        reason = w.preservation_reason("R1")
        self.assertEqual(repair.preservation_owners(old, reason, needs), ["R1"])
        for other in (
            w.preservation_reason("R2"),
            "Changed protected claim",
            reason + " R2",
        ):
            self.assertFalse(repair.preservation_owners(old, other, needs))
        old["review"]["checks"][0]["grade"] = "direct"
        self.assertFalse(repair.preservation_owners(old, reason, needs))
        missing = {}
        review = w.Review(checks=[], missed_question_parts=[], unsupported_claims=[])
        w.require_retained_answers(old["excluded_draft_errors"], review, missing)
        self.assertEqual(missing, {"preservation": [reason]})


class ForecastWordingTests(unittest.TestCase):
    def test_unmarked_comparison_periods_have_narrow_scope(self):
        q = "How did sales change in fiscal Q2 2024? Will growth slow in fiscal Q3 relative to Q2?"

        def mark(t, mode="conditional", question=q):
            return w.question_horizon.bind_quarter_codes(
                t, mode, question, w.adjacent_units
            )

        before = "If growth slows in fiscal Q3, sales could fall below Q2’s level."
        after = "If growth slows in fiscal {{Q|Q3}}, sales could fall below {{Q|Q2}}’s level."
        self.assertEqual(mark(before), after)
        self.assertEqual(mark(after), after)
        self.assertEqual(mark(before, "fact"), before)
        self.assertEqual(mark(before, question="Will growth slow in Q3?"), before)
        for text in (
            "Sales in calendar Q3 might fall.",
            "Sales in Q3 2025 might fall.",
            "Sales in Q3.5 could fall.",
            "Sales in Q1 could fall.",
            "The Audi Q3 could sell well.",
            "Costs could fall to Q3 million.",
            "Year-over-year growth might rise to {{P2|Q3 2024}}.",
        ):
            self.assertEqual(mark(text), text)

    def test_keep_the_explicit_basis_on_a_named_forecast_comparator(self):
        q = "How did fiscal Q2 2024 sales change? Will same-store sales growth slow in fiscal Q3 relative to Q2?"
        text = "The benchmark for {{Q|fiscal Q3}} is the prior period growth rate."
        bind = w.question_horizon.labelled_quarter
        self.assertIn("fiscal {{Q|Q3}}", bind(text, "fact", q, w.adjacent_units))
        for bad in (
            text.replace("fiscal", "calendar"),
            text.replace("Q3", "Q4"),
            text.replace("Q3}}", "Q3}} 2025"),
            text.replace("benchmark for", "growth in"),
            text.replace("for ", "for calendar "),
        ):
            self.assertEqual(bind(bad, "fact", q, w.adjacent_units), bad)
        self.assertEqual(
            w.question_horizon.forecast_wording(q)["forecast_period_wording"][
                "phrases"
            ],
            ["in fiscal {{Q|Q3}} relative to {{Q|Q2}}"],
        )
        self.assertFalse(
            w.question_horizon.forecast_wording(q.replace("Q2?", "Q2 2024?"))
        )
        task = w.Task(q, "2024-08-15")
        self.assertIn(
            "prior-year base", w.first_request(task, "adaptive")["instructions"]
        )
        self.assertNotIn(
            "prior-year base", w.first_request(task, "team")["instructions"]
        )
        self.assertEqual(
            json.loads(w.first_request(task, "adaptive")["input"]), task.public()
        )

    def test_rank_legal_completion_separately_from_a_published_timetable(self):
        for q in (
            "Will they complete the combination by June?",
            "Is the acquisition likely to close by year-end?",
            "Will the spin-off be completed before the deadline?",
        ):
            guidance = w.decision_leads.closing_decision(q)
            self.assertIn("missing it", guidance["decision"])
            self.assertIn("planning assumption", guidance["review"])
        for q in (
            "When did the merger close?",
            "Will sales improve by May?",
            "Could margin pressure rise after a deal?",
        ):
            self.assertFalse(w.decision_leads.closing_decision(q))

    def test_write_only_the_horizon_in_the_question(self):
        for phrase, example in [
            ("in October", "in {{Q|October}}"),
            ("in Q2", "in {{Q|Q2}}"),
            ("in the second quarter", "in the second quarter"),
            ("during March", "during {{Q|March}}"),
        ]:
            q = "What happened in January 2023? Will prices rise " + phrase + "?"
            hint = w.question_horizon.forecast_wording(q)
            self.assertEqual(hint["forecast_period_wording"]["phrases"], [example])
        for q in (
            "Will prices rise in October 2025?",
            "Will prices rise in October 31?",
            "Will sales rise in Q2 FY2025?",
            "Will sales rise in the second quarter of 2025?",
            "Did they cut rates in April?",
            "Will rates rise in June's meeting?",
            "Will sales rise in Q25?",
        ):
            self.assertFalse(w.question_horizon.forecast_wording(q), q)

    def test_comparative_months_preserve_direction_and_qualifiers(self):
        q = "Will annual inflation be higher in December than in November?"
        check = w.question_horizon.paired_month
        for mode in ("conditional", "interpretation"):
            self.assertTrue(
                check("December", q, mode, "I forecast the first ", " annual rate")
            )
            self.assertTrue(
                check("November", q, mode, "I forecast a rate above ", "’s {{P2|3%}}.")
            )
            self.assertFalse(
                check("December", q, mode, "I forecast the first ", " 2028 rate")
            )
            self.assertFalse(
                check("November", q, mode, "I forecast the first ", " annual rate")
            )
            self.assertFalse(
                check("November", q, mode, "I forecast a rate above ", "'s 3%.")
            )
            self.assertFalse(
                check(
                    "December",
                    q.replace("December", "July"),
                    mode,
                    "I forecast the first ",
                    " annual rate",
                )
            )
        for mode in ("fact", "interpretation"):
            self.assertFalse(check("December", q, mode, "The first ", " annual rate"))
        self.assertFalse(
            check("December", q, "fact", "I forecast the first ", " annual rate")
        )

    def test_possessive_baseline_must_match_the_printed_observation_month(self):
        task = w.Task(
            "Will annual inflation be higher in December than in November?",
            "2023-12-14",
        )
        for mode in ("conditional", "interpretation"):
            for name in ("November", "October", "a recent month"):
                quote = "The annual inflation rate was 3.1% in " + name + "."
                refs = {
                    "P1": {
                        "text": quote,
                        "url": "https://example.org/prices",
                        "proof": {"locator": "p. 1"},
                    }
                }
                c = w.Claim(
                    mode=mode,
                    text="I forecast the first {{Q|December}} annual rate will be above {{Q|November}}’s {{P1|3.1%}}.",
                    citations=[w.core.Ref(passage="P1", quote=quote)],
                )
                with self.subTest(mode=mode, month=name):
                    if name == "November":
                        self.assertIn(
                            "November", w.compile_claim(c, task, refs, {})["text"]
                        )
                    else:
                        with self.assertRaisesRegex(ValueError, "comparison month"):
                            w.compile_claim(c, task, refs, {})

    def test_same_month_from_a_different_year_cannot_supply_the_baseline(self):
        q = "How did November 2024 inflation change? Will annual inflation be higher in December than in November?"
        for label in ("November 2020", "November", "November 2024"):
            text = f"Annual inflation was 3.1% in {label}."
            with self.subTest(period=label):
                args = (
                    "November",
                    "’s {{P1|3.1%}}.",
                    {"P1": [text]},
                    {"P1": {"text": text}},
                    q,
                )
                if label == "November 2024":
                    w.question_horizon.verify_month_baseline(*args)
                else:
                    with self.assertRaisesRegex(ValueError, "comparison month"):
                        w.question_horizon.verify_month_baseline(*args)

    def test_review_floor_is_replayed_and_stays_scoped_to_new_recoveries(self):
        from decimal import Decimal
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from evaluations.financegym_v2 import model_meter as meter
        from scripts.disney_hulu_case import CaseError
        from scripts.research_team import new_record
        from tests.test_financegym_v2_review_budget import CountedTransport

        ticket = {"arm": "adaptive", "policy": repair.POLICY}
        prompt = w.typed_prompt(w.MODEL, "Review", {}, repair.RecoveryReview)
        for n in (768, 899, 900):
            with self.subTest(n=n), TemporaryDirectory() as tmp:
                balance = meter.reservation_cost(8821, n, w.MODEL)
                p = Path(tmp) / "check"
                record = new_record({}, p, balance)
                record["ticket"] = ticket.copy()
                transport = CountedTransport()
                session = meter.Meter(p, record, transport)
                output = session("review.recheck", prompt, 2100, keep_usd=Decimal(0))
                self.assertEqual(transport.generations, [900] if n == 900 else [])
                self.assertEqual(output, "{}" if n == 900 else None)
                self.assertFalse(meter.verify_ledger(record)[1])
                saved = meter.Meter(p, record, None, continuing=True)
                self.assertEqual(
                    saved("review.recheck", prompt, 2100, keep_usd=Decimal(0)), output
                )
                if n < 900:
                    self.assertEqual(record["events"], [["skip", "review.recheck"]])
                    record["ticket"]["policy"] = "previous"
                    with self.assertRaises(CaseError):
                        meter.verify_ledger(record)
                    self.assertEqual(
                        meter.funded_limit(
                            "review.recheck",
                            w.MODEL,
                            8821,
                            balance,
                            2100,
                            ticket=record["ticket"],
                        ),
                        n,
                    )
        with self.assertRaises(CaseError):
            meter.funded_limit(
                "review.recheck", w.MODEL, 8821, balance, 899, ticket=ticket
            )


class FilingLabels(unittest.TestCase):
    def test_spelled_document_metadata_is_not_a_financial_operand(self):
        p = {
            "kind": "sec_filing",
            "publisher": "Example Company",
            "locator": "Risk Factors",
            "title": "Example Company — SEC 10-Q, accession 0000000001-23-000018",
            "edition": w.ownership.ARCHIVES + "1/000000000123000018/report.htm",
            "available": "2023-10-13",
            "text": "The transaction remains subject to approvals.",
        }
        p["url"] = p["edition"] + "#:~:text=The%20transaction"
        task = w.Task("What could delay closing?", "2023-10-14")

        def render(label="Form 10-Q", **changes):
            claim = w.Claim(
                mode="fact",
                text="The " + label + " describes conditions for completion.",
                citations=[w.core.Ref(passage="P1", quote=p["text"])],
            )
            return w.compile_claim(
                claim,
                task,
                {"P1": {**p, **changes, "proof": {"locator": p["locator"]}}},
                {},
            )["text"]

        self.assertIn("Form 10-Q", render())
        for label in [
            "Form 10-K",
            "Form 10-Q/A",
            "Form 10-Q million",
            "Form 10-Q and $10 million",
        ]:
            with self.assertRaises(ValueError):
                render(label)
        for changes in [
            {"kind": "wayback"},
            {"edition": p["edition"].replace("018", "019")},
            {"available": "2023-10-15"},
            {"url": "https://example.org"},
            {"title": "Form 10-Q"},
        ]:
            with self.assertRaises(ValueError):
                render(**changes)

    def test_specialist_cannot_spend_full_writer_length_on_every_hypothesis(self):
        msg = w.typed_prompt(w.ASTRA_63, "Forecast", {}, w.FocusedOutlookNotes)
        w.constrain_forecast_ids(msg, {"P1": {}})
        fields = msg["text"]["format"]["schema"]["$defs"]["Claim"]["properties"]
        self.assertEqual(
            (fields["citations"]["maxItems"], fields["text"]["maxLength"]), (2, 520)
        )
        self.assertEqual(
            w.Claim.model_json_schema()["properties"]["text"]["maxLength"], 800
        )


class PrintedUnitsTests(unittest.TestCase):
    def test_keep_exact_rate_sign_and_unit_and_dollar_scope(self):
        from evaluations.financegym_v2 import calculations, operand_units
        from tests.test_financegym_v2_printed_operands import operation, plan, source

        for literal, text in (
            ("10%", "The measure was 10."),
            ("10%", "The measure was 110%."),
            ("10%", "The measure was 10.5%."),
            ("$55.00", "The offer was C$55.00."),
            ("$55.00", "The offer was $55.00 million."),
            ("50 USD", "The cost was 50 CAD."),
        ):
            self.assertEqual(operand_units.amount_token(literal, text), literal)
        for text in ("It fell by (10%).", "It was −10%.", "It was - 10%."):
            with self.assertRaises(ValueError):
                operand_units.amount_token("10%", text)

        data = {
            "P1": source("The offer was $60.00 per share, a 20% premium.", "filing")
        }

        def value(target):
            return calculations.compile_plan(
                plan(
                    [operation("P1:$60.00", "P1:20%", target, "price_before_premium")]
                ),
                data,
                None,
            )

        result, errors = value("$ per share")
        self.assertFalse(errors)
        self.assertEqual(float(result["C1"]["value"]), 50)
        self.assertFalse(value("EUR per share")[0])

    def test_typed_filings_use_unscaled_currency_and_reject_ambiguous_dollars(self):
        from evaluations.financegym_v2 import calculations
        from tests.test_financegym_v2_printed_operands import operation, plan, source

        data = {
            "P1": source("Operating income was US$20 million.", "report"),
            "P2": {
                **source(
                    "Revenue = 200000000 USD; period 2024-04-01 to 2024-06-30. SEC 10-Q filed 2024-07-25.",
                    "facts",
                ),
                "kind": "sec_xbrl",
            },
        }

        def margin(num):
            return calculations.compile_plan(
                plan(
                    [
                        operation(
                            "P1:" + num, "P2:200000000 USD", "percent", "ratio_percent"
                        )
                    ]
                ),
                data,
                None,
            )

        result, errors = margin("US$20 million")
        self.assertFalse(errors)
        self.assertEqual(float(result["C1"]["value"]), 10)
        data["P1"]["text"] = "Operating income was $20 million."
        self.assertFalse(margin("$20 million")[0])


class CompanionTests(unittest.TestCase):
    def setUp(self):
        self.q = "How did wireless revenue change in Q1 2024? Will net phone additions improve?"
        self.p = Passage(
            "Example Q1 2024",
            "https://example.org/quarter#1",
            "https://example.org/quarter",
            "Example",
            "2024-04-23",
            "sec_current_report",
            "1",
            "Consumer reported 5,000 postpaid phone net losses.",
        )
        self.other = replace(
            self.p,
            locator="2",
            url=self.p.edition + "#2",
            text="Business reported 7,000 postpaid phone net additions in Q1 2024.",
        )

    def test_matching_segment_and_locked_scope(self):
        candidates = [
            replace(self.other, edition="https://example.org/other"),
            replace(self.other, available="2024-06-02"),
            replace(self.other, publisher="Other"),
            replace(self.other, url="http://example.org/quarter"),
            replace(self.other, text=self.other.text.replace("Q1", "Q4")),
            replace(self.other, text=self.other.text.replace("phone", "tablet")),
            replace(self.other, text=self.other.text + " " * 1800),
        ]
        for rows, expected in [
            (candidates, []),
            (candidates + [self.other], [self.other]),
        ]:
            self.assertEqual(
                forecast.comparisons(self.q, {"P1": self.p}, rows, "2024-04-24"),
                expected,
            )
        self.assertFalse(
            forecast.comparisons(
                self.q, {"P1": self.p, "P2": self.other}, [self.other], "2024-04-24"
            )
        )

    def test_keep_price_and_units_together(self):
        q = "What drove the average basket in Q1 2024?"
        row = replace(
            self.other, text="Higher unit prices offset fewer items per transaction."
        )
        self.assertEqual(
            forecast.comparisons(q, {"P1": self.p}, [row], "2024-04-24"), [row]
        )
        self.assertFalse(forecast.companion_rows(q, [self.p], [row], "2024-04-24", 10))

    def test_planner_and_all_forecast_fields_share_a_comparator(self):
        ask = "Will year-over-year revenue growth slow in Q3?"
        q = "What happened to revenue in Q2 2024? " + ask
        guide = forecast.growth_comparison(q)
        task = w.Task(q, "2024-08-09")
        plan = w.first_request(task, "adaptive")
        self.assertIn(guide, plan["instructions"])
        self.assertEqual(json.loads(plan["input"]), task.public())
        self.assertNotIn(guide, w.first_request(task, "team")["instructions"])
        context = {
            "question": q,
            "needs": {"R1": {"anchor": ask}},
            "growth_comparison": guide,
        }
        wrong = "Q3 growth at 4.5% would be a slowdown against the year-earlier 5%."
        correct = (
            "At 4.5% Q3 would exceed Q2 growth of 4%, even below the year-earlier 5%."
        )
        keys = ("base_case", "reversal", "alternative", "R1")
        for text in (wrong, correct):
            issues = {}
            forecast.check_growth_reversal(
                context, {k: [{"text": text}] for k in keys}, issues
            )
            self.assertEqual(set(issues), set(keys) if text == wrong else set())
        self.assertIsNone(
            forecast.growth_comparison(q.replace("slow", "be higher than 5%"))
        )
