"""Replay the published development measurements with no API or private records."""

import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase


class DeliveryStudy(TestCase):
    root = (
        Path(__file__).resolve().parents[1]
        / "evaluations/financegym_v2/research/paired-confirmation"
    )

    def test_public_results_and_tamper_detection(self):
        with TemporaryDirectory() as temp:
            home = Path(temp)
            for name in ("delivery.py", "astra.py", "validation.py", "delivery.csv"):
                shutil.copyfile(self.root / name, home / name)
            script = [sys.executable, "-B", "delivery.py"]
            result = subprocess.run(
                script, cwd=home, text=True, capture_output=True, check=True
            )
            for n in (7, 8):
                self.assertIn(f"Panel {n} · 12 paired events", result.stdout)
            self.assertIn("Both panels meet the measured targets False", result.stdout)
            with (home / "delivery.csv").open("ab") as fp:
                fp.write(b"\n")
            changed = subprocess.run(
                script, cwd=home, text=True, capture_output=True, check=False
            )
            self.assertNotEqual(changed.returncode, 0)
            self.assertIn("Measurements changed", changed.stderr)

    def test_missing_reports_and_grading_totals(self):
        check = """
from delivery import COSTS,FINGERPRINT,check,coverage,gates,read_results
panels=read_results("delivery.csv",FINGERPRINT,COSTS)
for n,rows in panels.items():
    summary=coverage(pair["adaptive"] for pair in rows.values())
    missing=sum(pair["adaptive"]["released"]=="0" for pair in rows.values())
    check(missing>0 and not gates(rows)["all_reports_delivered"],"Unreturned cases dropped")
    for key,count in (("history",4),("outlook",3)):
        check(summary[key]["items"]==2*count*len(rows),"Incomplete denominator")
        check(summary[key]["zeros"]>=2*count*missing,"Missing scores counted as delivered")
    row=next(p["adaptive"]for p in rows.values() if p["adaptive"]["released"]=="1")
    for change in ({"history_marks_a":"4 4 4"}, {"outlook_marks_b":"-1 4 5"}, {"material_b":""}):
        try:
            coverage([row|change])
        except ValueError:
            continue
        raise AssertionError("Accepted inconsistent rating")
"""
        subprocess.run([sys.executable, "-B", "-c", check], cwd=self.root, check=True)

    def test_held_out_regression_and_funding_checks_are_portable(self):
        with TemporaryDirectory() as temp:
            home = Path(temp)
            for name in (
                "delivery.py",
                "astra.py",
                "validation.py",
                "delivery.csv",
                "unreleased.csv",
                "confirmation.py",
                "regressions.csv",
                "prospective.csv",
            ):
                shutil.copyfile(self.root / name, home / name)
            for item in self.root.glob("adaptive-*.csv"):
                shutil.copyfile(item, home / item.name)
            script = [sys.executable, "-B", "confirmation.py"]
            result = subprocess.run(
                script, cwd=home, text=True, capture_output=True, check=True
            )
            self.assertIn("Fresh event pairs 12", result.stdout)
            self.assertIn("Original failures with a later release", result.stdout)
            self.assertIn("Final four, repeated cost pattern only", result.stdout)
            for name in (
                "unreleased.csv",
                "prospective.csv",
                "regressions.csv",
                "delivery.csv",
            ):
                file = home / name
                before = file.read_bytes()
                file.write_bytes(before + bytes([10]))
                changed = subprocess.run(
                    script, cwd=home, text=True, capture_output=True, check=False
                )
                self.assertNotEqual(changed.returncode, 0)
                file.write_bytes(before)
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-c",
                    """
from decimal import Decimal as D
from confirmation import cost_stress
p=cost_stress([(D(".25"),D(".25"))])
assert p["affordable_rotations"]==1
assert cost_stress([(D(".25"),D(".26"))])["affordable_rotations"]==0
for pair in ((".20",".19"),("-.01",".10"),(".50",".66")):
    try:
        cost_stress([tuple(map(D,pair))])
    except ValueError:
        continue
    raise AssertionError("Invalid charge admitted")
""",
                ],
                cwd=home,
                check=True,
            )
