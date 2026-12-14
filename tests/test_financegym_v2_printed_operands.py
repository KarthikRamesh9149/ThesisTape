"""Replay GM's actual provider operation outputs and protect literal, sign and unit boundaries."""

import hashlib
import json
import unittest
from decimal import Decimal

from evaluations.financegym_v2 import calculations


def source(text, edition):
    return {
        "text": text,
        "edition": edition,
        "locator": "original passage",
    }


def plan(rows):
    return calculations.Plan.model_validate({"operations": rows}).operations


def operation(left, right, unit="USD", operator="subtract"):
    return {
        "metric": "Series change",
        "unit": unit,
        "operator": operator,
        "left": left,
        "right": right,
    }


class PrintedOperandTests(unittest.TestCase):
    def test_original_model_operations_on_saved_gm_release_excerpts(self):
        def row(metric, unit, operator, left, right):
            return {
                "metric": metric,
                "unit": unit,
                "operator": operator,
                "left": left,
                "right": right,
            }

        outputs = [
            [
                row(
                    "EV share of US deliveries",
                    "percent",
                    "ratio_percent",
                    "P2:21930",
                    "P10:696086",
                )
            ],
            [
                row(
                    "Q1 US EV deliveries",
                    "deliveries",
                    "subtract",
                    "P2:38355",
                    "P2:21930",
                ),
                row(
                    "Sequential US EV delivery growth",
                    "percent",
                    "change_percent",
                    "P2:21930",
                    "C2",
                ),
                row(
                    "Q1 overall US deliveries",
                    "deliveries",
                    "subtract",
                    "P10:1290319",
                    "P10:696086",
                ),
                row(
                    "Sequential overall delivery growth",
                    "percent",
                    "change_percent",
                    "P10:696086",
                    "C4",
                ),
            ],
        ]
        # These digests identify the two original model response texts, without recording provider identifiers.
        self.assertEqual(
            [
                hashlib.sha256(
                    json.dumps({"operations": v}, separators=(",", ":")).encode()
                ).hexdigest()
                for v in outputs
            ],
            [
                "a3e81e9249dc0118e326590cb9a196a3dd4dd0f82d4eb0a0d751a77c5b34ecc5",
                "be953b203592b984695db176567b5ace0ec2087b637de4b7daeaa75474b04ac7",
            ],
        )
        passages = {
            "P2": source(
                "38,355 EV deliveries, including the 21,930 units in Q2.",
                "https://web.archive.org/web/20240711020908/https://www.batterytechonline.com/automotive-mobility/gm-achieves-record-ev-sales-in-q2-2024-signaling-strong-growth-in-the-electric-vehicle-market",
            ),
            "P10": source(
                "delivered 696,086 vehicles in the U.S., up 0.6% year-over-year, in the second quarter of 2024 and 1,290,319 vehicles in the U.S.",
                "https://web.archive.org/web/20240703195608/https://investor.gm.com/news-releases/news-release-details/us-q2-and-first-half-sales-growing-evs-pulling-ahead-trucks-and",
            ),
        }
        values, errors = calculations.compile_plan(
            plan(outputs[0] + outputs[1]), passages, None
        )
        self.assertFalse(errors)
        self.assertEqual(
            [Decimal(values[k]["value"]).quantize(Decimal("0.01")) for k in values],
            list(map(Decimal, ["3.15", "16425", "33.52", "594233", "17.14"])),
        )
        self.assertEqual(values["C4"]["left"], "P10:1,290,319")
        self.assertIn("696,086", values["C5"]["expression"])

    def test_corrupted_comma_decimal_sign_and_currency_cannot_pass(self):
        for text, left, unit in [
            ("USD 1,295.50", "1295.5", "USD"),
            ("USD 1,295", "1296", "USD"),
            ("USD 1,29,500", "129500", "USD"),
            ("USD 12,950", "1,29,50", "USD"),
            ("USD 1.295", "1295", "USD"),
            ("USD 1,295", "295", "USD"),
            ("USD (1,295)", "1295", "USD"),
            ("USD −1,295", "1295", "USD"),
            ("−$1,295", "1295", "USD"),
            ("($1,295)", "1295", "USD"),
            ("( 1,295 USD )", "1295", "USD"),
            ("- 1,295 vehicles", "1295", "deliveries"),
            ("EUR 1,295 million", "1295", "USD million"),
            ("USD 1,295 million and EUR 1295 million", "1295", "USD million"),
            ("USD 1,295 million and EUR 1,295 million", "1295", "USD million"),
        ]:
            with self.subTest(text=text, left=left, unit=unit):
                values, errors = calculations.compile_plan(
                    plan([operation("P1:" + left, "P1:" + left, unit)]),
                    {"P1": source(text, "a")},
                    None,
                )
                self.assertFalse(values)
                self.assertIn("C1", errors)

    def test_grouping_preserves_negative_sign_and_decimal_precision(self):
        values, errors = calculations.compile_plan(
            plan([operation("P1:-1295.50", "P1:1000.25", "USD million")]),
            {"P1": source("USD −1,295.50 million and USD 1,000.25 million", "a")},
            None,
        )
        self.assertFalse(errors)
        self.assertEqual(Decimal(values["C1"]["value"]), Decimal("-2295.75"))
        self.assertEqual(values["C1"]["left"], "P1:-1,295.50")

    def test_identical_units_with_both_printed_spellings_keep_the_exact_reference(self):
        values, errors = calculations.compile_plan(
            plan([operation("P1:1295", "P1:1000", "USD million")]),
            {
                "P1": source(
                    "USD 1,295 million, also expressed as USD 1295 million, versus USD 1,000 million.",
                    "a",
                )
            },
            None,
        )
        self.assertFalse(errors)
        self.assertEqual(values["C1"]["left"], "P1:1295")
        self.assertEqual(Decimal(values["C1"]["value"]), 295)

    def test_unknown_scale_unrelated_counts_and_currency_still_fail(self):
        for a, b, unit in [
            ("1,290 units", "USD 1,100 million", "units"),
            ("1,290 vehicles", "1,100 shares", "vehicles"),
            ("1,290", "1,100", "units"),
        ]:
            with self.subTest(a=a, b=b):
                values, errors = calculations.compile_plan(
                    plan([operation("P1:1290", "P2:1100", unit)]),
                    {"P1": source(a, "a"), "P2": source(b, "b")},
                    None,
                )
                self.assertFalse(values)
                self.assertIn("C1", errors)
