"""Development and benchmark funding gates share an immutable, deduplicated history."""

from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from evaluations.financegym_v2 import astra_spend as spend
from evaluations.financegym_v2 import batch, fresh_spend
from scripts.run_checkpoint import load_receipt

ROOT = batch.RUN.parent
HISTORY = ROOT / spend.NAME


class DevelopmentCosts(TestCase):
    def test_existing_development_balance_is_nonrenewable_and_held_once(self):
        available = spend.development_available
        start, hold = spend.CARRY_SETTLED, spend.CARRY_HELD
        self.assertEqual(spend.OPENING + spend.LIMIT - start - hold, D("20.9529916"))
        self.assertEqual(available(start, hold, D(30)), D("20.95"))
        self.assertEqual(available(start + D(2), hold + D(".1"), D(40)), D("18.85"))
        self.assertEqual(available(start + D("2.1"), hold, D(40)), D("18.85"))
        self.assertEqual(available(start, hold, D(3)), D(3) - hold)
        self.assertEqual(available(start, hold, D(".01")), 0)
        self.assertEqual(available(start + D("20.95"), hold, D(100)), 0)
        for args in [
            (start - D(".01"), hold, D(30)),
            (start, D(0), D(30)),
            (start, hold, D("NaN")),
            (start, hold, D(-1)),
            (start, hold, D("Infinity")),
        ]:
            with self.assertRaises(ValueError):
                available(*args)
        self.assertEqual(batch.BENCHMARK_LIMIT, D(100))

    def test_only_paired_public_development_can_use_remainder(self):
        with (
            TemporaryDirectory() as d,
            patch.dict(spend.PAIRED, {"sample": (20, 1)}),
            patch.dict(spend.ADAPTIVE_CAPS, {"sample": D(".65")}),
        ):
            folder = Path(d) / "dec14-validation"
            folder.mkdir()
            (folder / "panel-20.md").write_bytes(b"test")
            start, hold = spend.CARRY_SETTLED, spend.CARRY_HELD
            tickets = [
                {
                    "question": "example",
                    "cutoff": "2024-11-01",
                    "arm": a,
                    "cap_usd": x,
                    "source_mode": "public-web",
                }
                for a, x in (("v1", ".30"), ("adaptive", ".65"))
            ]
            plan = {
                "tickets": tickets,
                "n": 20,
                "protocol": spend.digest(b"test"),
                "credit_floor": "21",
                "protected": str(hold),
                "amendment": spend.AUTHORITY,
                "ceiling_including_new_spend": str(start + D(".95")),
            }

            def audit(prior=start):
                spend._validation_funding(
                    Path(d) / "work", "sample", plan, prior, hold, D(".95")
                )

            audit()
            for changes in [
                {"n": 19},
                {"amendment": "other"},
                {"credit_floor": "1"},
                {"protected": "0"},
                {"tickets": tickets[:-1]},
            ]:
                with patch.dict(plan, changes), self.assertRaises(ValueError):
                    audit()
            for changes in [
                {"cap_usd": "0.4"},
                {"source_mode": "official"},
                {"arm": "adaptive"},
                {"cutoff": "2024-12-01"},
            ]:
                with patch.dict(tickets[0], changes), self.assertRaises(ValueError):
                    audit()
            with (
                patch.dict(plan, ceiling_including_new_spend=str(start + D("20.96"))),
                self.assertRaises(ValueError),
            ):
                audit(start + D("20.01"))

    def test_receipts_cannot_be_omitted_or_reset(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            with self.assertRaisesRegex(ValueError, "Missing development history"):
                spend.reconcile(spend.OPENING, root, {"previous"})
            (root / spend.NAME).mkdir()
            for amount, known in [(D(0), {"previous"}), (spend.OPENING, set())]:
                with self.assertRaisesRegex(ValueError, "Missing development history"):
                    spend.reconcile(amount, root, known)
            with (
                patch.object(
                    spend,
                    "pinned",
                    return_value={
                        "cap": "83",
                        "settled_opening": str(spend.OPENING),
                        "id": spend.NAME,
                        "observed_credits": str(spend.LIMIT),
                        "retained_prior": str(fresh_spend.RETAINED),
                    },
                ),
                self.assertRaisesRegex(ValueError, "Missing or additional"),
            ):
                spend.reconcile(spend.OPENING, root, {"prior"})

    def test_validation_keeps_prior_holds_and_smaller_limits(self):
        with TemporaryDirectory() as d:
            parent = Path(d)
            protocol = parent / "dec14-validation" / "protocol.md"
            protocol.parent.mkdir()
            protocol.write_bytes(b"sealed")
            tickets = [
                {"question": str(i), "cutoff": "2024-01-01", "arm": arm}
                for i in range(16)
                for arm in spend.CAPS
            ]
            plan = {
                "n": 5,
                "protocol": spend.digest(b"sealed"),
                "tickets": tickets,
                "protected": ".1008425",
                "credit_floor": "40.00",
                "ceiling_including_new_spend": "206.6945944",
            }

            def check(prior="188.2945944", held=".1008425", allocation="18.40"):
                spend._validation_funding(
                    parent / "work",
                    spend.VALIDATION,
                    plan,
                    D(prior),
                    D(held),
                    D(allocation),
                )

            check()
            for changes in (
                {"protected": ".042365"},
                {"credit_floor": "30.50"},
                {"ceiling_including_new_spend": "211"},
                {"tickets": tickets[:-1] + [tickets[0]]},
                {"tickets": tickets[:-1] + [dict(tickets[-1], cutoff="2024-01-02")]},
            ):
                with (
                    patch.dict(plan, changes),
                    self.assertRaisesRegex(ValueError, "Unfunded or unpaired"),
                ):
                    check()
            for kwargs in (
                {"prior": "167.5722916"},
                {"held": "0"},
                {"allocation": "18.41"},
            ):
                with self.assertRaisesRegex(ValueError, "Unfunded or unpaired"):
                    check(**kwargs)
            with (
                patch.object(spend.screen_spend, "PROJECT_LIMIT", D("218.79")),
                self.assertRaisesRegex(ValueError, "Unfunded or unpaired"),
            ):
                check()
            protocol.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "Unverified development protocol"):
                check()

    def test_follow_up_cannot_reuse_prior_capacity_or_registration(self):
        with TemporaryDirectory() as d:
            parent = Path(d)
            folder = parent / "dec14-validation"
            folder.mkdir()
            (folder / "followup.md").write_bytes(b"later")
            plan = {
                "n": 6,
                "protocol": spend.digest(b"later"),
                "tickets": [
                    {"question": str(i), "cutoff": "2023-01-04", "arm": arm}
                    for i in range(12)
                    for arm in spend.CAPS
                ],
                "credit_floor": "31.00",
                "protected": ".1008425",
                "ceiling_including_new_spend": "209.4971380",
            }

            def check(reg=spend.FOLLOW_UP, reserved="13.80"):
                spend._validation_funding(
                    parent / "data",
                    reg,
                    plan,
                    D("195.6971380"),
                    D(".1008425"),
                    D(reserved),
                )

            check()
            with self.assertRaisesRegex(ValueError, "Unverified development protocol"):
                check(spend.VALIDATION)
            with self.assertRaisesRegex(ValueError, "Unregistered validation panel"):
                check("other")
            with self.assertRaisesRegex(ValueError, "Unfunded or unpaired"):
                check(reserved="18.40")

            (folder / "delivery.md").write_bytes(b"new study")
            with self.assertRaisesRegex(ValueError, "Unverified development protocol"):
                check(spend.DELIVERY)
            plan.update(n=7, protocol=spend.digest(b"new study"))
            check(spend.DELIVERY)
            with self.assertRaisesRegex(ValueError, "Unverified development protocol"):
                check(spend.FOLLOW_UP)
            (folder / "transfer.md").write_bytes(b"transfer")
            with self.assertRaisesRegex(ValueError, "Unverified development protocol"):
                check(spend.TRANSFER)
            plan.update(n=8, protocol=spend.digest(b"transfer"))
            check(spend.TRANSFER)
            with self.assertRaisesRegex(ValueError, "Unverified development protocol"):
                check(spend.DELIVERY)
            plan.update(n=7, protocol=spend.digest(b"new study"))
            plan["tickets"][-1] = plan["tickets"][0]
            with self.assertRaisesRegex(ValueError, "Unfunded or unpaired"):
                check(spend.DELIVERY)

    def test_regression_funding_cannot_repeat_controls_or_expand_the_sample(self):
        with TemporaryDirectory() as base:
            parent = Path(base)
            folder = parent / "dec14-validation"
            folder.mkdir()
            (folder / "repair-regression.md").write_bytes(b"delivery check")
            tickets = [
                {"arm": "adaptive", "cutoff": "2023-09-28", "question": str(i)}
                for i in range(3)
            ]
            plan = {
                "n": 9,
                "protocol": spend.digest(b"delivery check"),
                "tickets": tickets,
                "credit_floor": "19.00",
                "protected": "0.1008425",
                "ceiling_including_new_spend": "196.55",
            }

            def check(reg=spend.REGRESSION, amount="2.55"):
                spend._validation_funding(
                    parent / "data", reg, plan, D(194), D(".1008425"), D(amount)
                )

            check()
            for changes in (
                {"n": 8},
                {"tickets": tickets + [dict(tickets[0], arm="v1")]},
                {"tickets": [tickets[0], tickets[0], tickets[2]]},
                {"tickets": [dict(t, arm="v1") for t in tickets]},
                {"protected": "0"},
                {"credit_floor": "12.5"},
            ):
                with patch.dict(plan, changes), self.assertRaises(ValueError):
                    check()
            with self.assertRaises(ValueError):
                check(spend.TRANSFER)
            with self.assertRaises(ValueError):
                check(amount="2.56")
            (folder / "rounding-regression.md").write_bytes(b"price check")
            plan.update(
                n=10,
                protocol=spend.digest(b"price check"),
                tickets=tickets[:1],
                ceiling_including_new_spend="194.85",
            )
            check(spend.ROUNDING, "0.85")
            with self.assertRaises(ValueError):
                check(spend.ROUNDING, "0.86")
            with self.assertRaises(ValueError):
                check(spend.REGRESSION, "0.85")
            with patch.dict(plan, tickets=tickets), self.assertRaises(ValueError):
                check(spend.ROUNDING, "0.85")

    def test_no_credit_or_replacement_for_a_service_failure(self):
        for i, (_, incident) in spend.SERVICE_STOPS.items():
            with self.subTest(panel=i):
                self.check_failed_dispatch(incident, ".65" if i == 13 else ".85")

    def check_failed_dispatch(self, incident, cap):
        with self.assertRaisesRegex(ValueError, "Unrecognised pending"):
            fresh_spend._failed_request(
                Path("work"), {}, {}, {}, {}, "other", set(), incident=incident
            )
        plan = {"tickets": [{"case": incident.case, "arm": "adaptive", "cap_usd": cap}]}
        row = {
            "state": "interrupted",
            "attempts": {"primary": {}},
            "release": None,
            "cost": ".04",
            "peak": ".12",
        }
        close = {"registration": incident.registration, "rows": {incident.case: row}}
        for change in (
            {"release": "published"},
            {"state": "qualified"},
            {"attempts": {"primary": {}, "recovery": {}}},
            {"peak": ".097"},
        ):
            with (
                patch.dict(row, change),
                self.assertRaisesRegex(ValueError, "Invalid service failure"),
            ):
                spend._audit(Path("work"), close, plan, set())

    def test_interrupted_prefix_must_stay_in_result(self):
        old = {
            "registration": "signature",
            "pending": ["a"],
            "closed": False,
            "rows": {},
        }
        saved = {
            "reg": "signature",
            "old": "old",
            "previous": {"a": {"preserve": {"lead.memo": "receipt"}, "cost": ".03"}},
        }
        call = {"stage": "lead.memo", "receipt": "receipt", "cost": ".03"}
        result = {
            "registration": "signature",
            "continuation": "signature",
            "previous_stop": "old",
            "rows": {"a": {"attempts": {"primary": {"calls": [call]}}}},
        }
        with patch.object(spend, "pinned", side_effect=[saved, old] * 3):
            spend._continuation(Path("work"), result, Path("source"), 1)
            for bad in ({"receipt": "unrelated"}, {"cost": "0"}):
                with (
                    patch.dict(call, bad),
                    self.assertRaisesRegex(ValueError, "pre-interruption"),
                ):
                    spend._continuation(Path("work"), result, Path("source"), 1)

    @skipUnless(
        (HISTORY / f"wave-{len(spend.CLOSED):02d}" / "close.json").is_file(),
        "Private development logs",
    )
    def test_full_exposure_and_earlier_id_reuse(self):
        total, hold = batch.current_exposure()
        earlier = fresh_spend.RETAINED + spend.FAILED.maximum
        self.assertEqual(earlier, D("0.1008425"))
        self.assertEqual(hold, earlier + spend.SERVICE_STOPS[13][1].maximum)
        self.assertEqual(hold, D("0.1608275"))
        # Preserve the exact earlier reconciliation and add each new panel once.
        accrued = D("214.3200989") + D("0.3329391")
        self.assertEqual(
            spend.LIMIT - (accrued - spend.OPENING) - earlier, D("35.8184111")
        )
        self.assertEqual(
            spend.CARRY_SETTLED,
            accrued
            + D("2.0253728")
            + D("0.9914508")
            + D("5.8221681")
            + D("1.1057256")
            + D("1.8610141")
            + D("0.9917107")
            + D("0.3702148")
            + D("1.2689786")
            + D("0.3687990"),
        )
        self.assertEqual(
            spend.LIMIT - (spend.CARRY_SETTLED - spend.OPENING) - spend.CARRY_HELD,
            D("20.9529916"),
        )
        cumulative = spend.CARRY_SETTLED
        cumulative += D("3.9957178")  # Panel 20
        cumulative += D("3.7538341")  # Panel 21
        cumulative += D("3.7921377")  # Panel 22
        cumulative += D("4.5009024")  # Panel 23
        cumulative += D("1.6729652")  # Panel 24
        cumulative += D("1.7792979")  # Panel 25
        cumulative += D("0.9526292")  # Panel 26
        self.assertEqual(total, cumulative)
        self.assertEqual(
            spend.development_available(total, hold, D(50)),
            spend.CARRY_LIMIT
            - (cumulative - spend.CARRY_SETTLED)
            - (hold - spend.CARRY_HELD),
        )
        rec = next((HISTORY / "wave-01").rglob("receipts/*.json"))
        with self.assertRaisesRegex(ValueError, "Repeated development receipt"):
            spend.reconcile(
                spend.OPENING, ROOT, {load_receipt(rec)["ids"]["response_id"]}
            )
        with (
            patch.object(spend, "CLOSED", spend.CLOSED[:-1]),
            self.assertRaisesRegex(ValueError, "Missing or additional"),
        ):
            spend.reconcile(spend.OPENING, ROOT, {"previous"})

    @skipUnless(
        (HISTORY / "wave-01" / "close.json").is_file(), "Private development logs"
    )
    def test_changing_the_receipt_model_is_detected(self):
        original = fresh_spend.load_receipt

        def changed(path):
            value = original(path)
            if value["stage"] == "forecast.analyze" and "adaptive" in path.parts:
                value["provider"]["model"] = "gpt-6.2-astra"
            return value

        with (
            patch.object(fresh_spend, "load_receipt", side_effect=changed),
            self.assertRaisesRegex(ValueError, "Unverified development receipt"),
        ):
            spend.reconcile(spend.OPENING, ROOT, {"prior"})
