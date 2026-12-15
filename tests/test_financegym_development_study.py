"""Check that the public development results stand alone and keep missed cases."""

import csv
import json
import shutil
import subprocess
import sys
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

ROOT = (
    Path(__file__).resolve().parents[1]
    / "evaluations/financegym_v2/research/paired-confirmation"
)


class DevelopmentStudy(TestCase):
    def test_repair_sensitivity_reconciles_originals_and_rejects_edits(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            for name in (
                "astra.py",
                "confirmation.py",
                "delivery.py",
                "validation.py",
                "development.csv",
                "development.py",
                "repair.py",
                "repair-cases.csv",
                "repair-requests.csv",
            ):
                shutil.copyfile(ROOT / name, folder / name)
            command = [sys.executable, "-B", "repair.py"]
            result = json.loads(subprocess.check_output(command, cwd=folder))
            full = result["all"]
            self.assertEqual(
                (full["events"], full["unreleased"], full["with_answers"]), (42, 31, 28)
            )
            self.assertEqual(full["excluded_releases"], 0)
            self.assertEqual(full["excluded_attempts"], 12)
            self.assertLess(full["writer_after"], full["writer_before"])
            self.assertEqual(
                result["last_eight_planned"]["historical_per_400"], "107.61"
            )
            self.assertGreater(D(full["size_sensitivity_per_400"]), D(100))
            for name in ("repair-cases.csv", "repair-requests.csv"):
                path = folder / name
                original = path.read_bytes()
                path.write_bytes(
                    original.split(b"\n", 2)[0] + b"\n" + original.split(b"\n", 2)[2]
                )
                run = subprocess.run(
                    command, cwd=folder, capture_output=True, check=False
                )
                self.assertNotEqual(run.returncode, 0)
                self.assertIn(b"Changed repair measurements", run.stderr)
                path.write_bytes(original)

    def test_public_replay_all_pairs_and_tamper_detection(self):
        with TemporaryDirectory() as temp:
            home = Path(temp)
            for name in (
                "astra.py",
                "confirmation.py",
                "delivery.py",
                "validation.py",
                "development.csv",
                "development.py",
            ):
                shutil.copyfile(ROOT / name, home / name)
            cmd = [sys.executable, "-B", "development.py"]
            data = json.loads(subprocess.check_output(cmd, cwd=home))
            report = home / "development.csv"
            with report.open(encoding="utf-8", newline="") as fp:
                rows = list(csv.DictReader(fp))
            self.assertEqual(data["fresh_events"], 42)
            planned = data["delivery_breakdown"]["planned"]
            self.assertEqual(planned["events"], 40)
            self.assertEqual(
                planned["unreleased_primary_reviews"],
                {
                    "available": 29,
                    "any_direct": 29,
                    "any_omission": 23,
                    "unsupported_or_wrong": 6,
                },
            )
            self.assertEqual(planned["both_delivered"], 11)
            self.assertEqual(planned["v1"]["correct_when_other_missing"], 15)
            self.assertEqual(planned["adaptive"]["correct_when_both_delivered"], 9)
            self.assertEqual(planned["v1"]["correct_when_both_delivered"], 8)
            for subgroup in data["delivery_breakdown"].values():
                for k in ("v1", "adaptive"):
                    x = subgroup[k]
                    self.assertEqual(
                        x["correct"],
                        x["correct_when_other_missing"]
                        + x["correct_when_both_delivered"],
                    )
                    self.assertLessEqual(x["correct"], x["released"])
            self.assertEqual(len(rows), 2 * data["fresh_events"])
            self.assertIsNone(data["official_v2_score"])
            self.assertEqual(data["estimated_development_usd"], "20.4474843")
            self.assertEqual(
                sum(D(r["cost_usd"]) for r in rows),
                D(data["estimated_development_usd"]),
            )
            self.assertEqual(
                D(data["estimated_development_usd"])
                + D(data["unspent_development_usd"]),
                D("20.95"),
            )
            self.assertGreaterEqual(D(data["unspent_development_usd"]), 0)
            for n, panel in data["panels"].items():
                with self.subTest(panel=n):
                    for key in ("adaptive", "v1"):
                        sample = [
                            r for r in rows if r["workflow"] == key and r["panel"] == n
                        ]
                        self.assertEqual(len(sample), panel["pairs"])
                        rel = [r for r in sample if int(r["released"])]
                        amounts = panel[key]["stage_usd"]
                        self.assertEqual(
                            sum(D(x) for x in amounts.values()),
                            sum(D(r["cost_usd"]) for r in sample),
                        )
                        self.assertEqual(
                            D(panel[key]["undelivered_usd"]),
                            sum(D(r["cost_usd"]) for r in sample if r not in rel),
                        )
                        self.assertEqual(len(rel), panel[key]["delivered"])
                        self.assertEqual(
                            sum(r["call_a"] == r["call_b"] == r["actual"] for r in rel),
                            panel[key]["correct"],
                        )
                        for measure in ("history", "outlook"):
                            total = sum(
                                int(r[f"{measure}_{c}"]) for c in "ab" for r in rel
                            )
                            self.assertAlmostEqual(
                                total / (2 * len(sample)),
                                panel[key][measure],
                                delta=0.00051,
                            )
                    self.assertEqual(panel["cost_sensitivity"]["ceiling"], "100")
            self.assertEqual(
                sum(
                    0 < D(r["first_review_peak_usd"] or 0) <= D(".42")
                    for r in rows
                    if int(r["panel"]) <= 25
                ),
                39,
            )
            self.assertTrue(
                all(D(r["committed_peak_usd"]) >= D(r["peak_usd"]) for r in rows)
            )
            self.assertEqual(data["panels"]["20"]["adaptive"]["correct"], 4)
            self.assertFalse(data["panels"]["20"]["targets"]["all_reports_delivered"])
            self.assertEqual(data["panels"]["22"]["adaptive"]["truncated"], 1)
            report.write_bytes(report.read_bytes() + b"\n")
            changed = subprocess.run(
                cmd, cwd=home, capture_output=True, text=True, check=False
            )
            self.assertNotEqual(changed.returncode, 0)
            self.assertIn("Measurements changed", changed.stderr)
