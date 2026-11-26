"""Verify a previously captured, independently graded reversal diagnostic without a provider."""

import argparse
import json
import subprocess
from pathlib import Path

from scripts.sol_baseline import json_bytes

from .. import forecasting
from ..evidence import digest
from .review_replay import recheck

RECORD = Path(__file__).with_name("reversal-replay.json")
VALIDATOR_REVISION = "ab491fc8733bd3697e5a29090c15166c15220759"


def evidence(directory):
    def raw(name):
        return (directory / name).read_bytes()

    proof = json.loads(raw("operator/final-replay.json"))
    original_bytes = raw("operator/captured.json")
    captured = json.loads(original_bytes)
    validator = Path(forecasting.__file__)
    validator_hash = digest(validator.read_bytes())
    if validator_hash != proof["candidate_forecasting_sha256"]:
        # Pin the recorded implementation even after other domains change. The loop
        # below still recompiles and compares both drafts with the current verifier.
        validator_hash = digest(
            subprocess.check_output(
                [
                    "git",
                    "show",
                    f"{VALIDATOR_REVISION}:evaluations/financegym_v2/forecasting.py",
                ],
                cwd=validator.parent,
            )
        )
    if (
        digest(original_bytes) != proof["frozen_capture_sha256"]
        or validator_hash != proof["candidate_forecasting_sha256"]
        or captured["registration"] != proof["registration"]
    ):
        raise ValueError(
            "Original capture, registration or candidate validator changed"
        )
    reports = raw("reader/reports.json")
    sealed = raw("operator/signed-grades.json")
    comparison = json.loads(raw("operator/comparison.json"))
    if (
        digest(reports) != proof["reader_reports_sha256"]
        or digest(raw("reader/sheet.json")) != proof["blank_sheet_sha256"]
        or digest(sealed) != comparison["sealed_sha256"]
        or proof["enrolled"] != len(captured["rows"])
        or comparison["official_score"] is not False
    ):
        raise ValueError("Changed blind packet, enrollment or grade seal")
    reader = json.loads(reports)
    if set(reader) != set(comparison["cases"]) or set(reader) != {
        r["case"] for r in captured["rows"]
    }:
        raise ValueError("Reader, captured run and grader enrolled different cases")
    result = []
    for case, audit in zip(captured["rows"], proof["rows"], strict=True):
        cid = case["case"]
        if cid != audit["case"]:
            raise ValueError("Reordered audit or original case")
        attempts, eligible = [], ""
        for attempt, recorded in zip(case["attempts"], audit["attempts"], strict=True):
            checked = recheck(attempt)
            if (
                any(checked[k] != recorded[k] for k in checked)
                or checked["original_memo_sha256"] != checked["recompiled_memo_sha256"]
                or recorded["old_decision"] != "withheld"
            ):
                raise ValueError(
                    "Recompiled memo or reviewer findings differ from the audit"
                )
            attempts.append(
                {
                    "stage": checked["attempt"],
                    "memo_sha256": checked["original_memo_sha256"],
                    "reviewer_receipt_sha256": checked[
                        "reviewer_output_receipt_sha256"
                    ],
                    "decision": checked["decision"],
                }
            )
            if checked["decision"] == "eligible_unchanged" and not eligible:
                eligible = attempt["memo"]
        if reader[cid]["memo"] != eligible:
            raise ValueError(
                "Reader memo differs from the first independently reviewed eligible text"
            )
        result.append(
            {
                "case": cid,
                "original_state": case["original_state"],
                "attempts": attempts,
                "retrospective_eligible": bool(eligible),
                "reader_grade": comparison["cases"][cid],
            }
        )
    return {
        "experiment": "retrospective release check and independent read of previously generated reports",
        "official_financegym_score": False,
        "additional_model_api_calls": 0,
        "registration": proof["registration"],
        "registered_engine": proof["frozen_engine"],
        "candidate_forecasting_sha256": proof["candidate_forecasting_sha256"],
        "private_capture_sha256": proof["frozen_capture_sha256"],
        "replay_manifest_sha256": digest(raw("operator/final-replay.json")),
        "reader_reports_sha256": digest(reports),
        "sealed_grades_sha256": digest(sealed),
        "scored_comparison_sha256": digest(raw("operator/comparison.json")),
        "enrolled": proof["enrolled"],
        "retrospective_eligible": proof["eligible"],
        "mean_across_enrolled": comparison["mean"],
        "cases": result,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory",
        type=Path,
        help="private retrospective packet with reader/ and operator/",
    )
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = json_bytes(evidence(args.directory))
    if args.check:
        if data != RECORD.read_bytes():
            raise SystemExit("Frozen retrospective proof differs")
        print(
            "Verified both enrolled cases, both sealed writer attempts and the independent grading record."
        )
    else:
        print(data.decode(), end="")


if __name__ == "__main__":
    main()
