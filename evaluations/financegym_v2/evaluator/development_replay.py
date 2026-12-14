"""Audit deterministic checks on the same saved development evidence. No new drafts, scores or dispatch."""

import argparse
from pathlib import Path

from scripts.run_checkpoint import load
from scripts.sol_baseline import json_bytes

from .. import calculations, preparation_spend, workflow
from ..__main__ import offline
from ..evidence import digest
from ..quality_account import require


def repeat(ledger, originals, records):
    traces = {
        rev: load(records / ("captured-" + rev + ".json"))
        for rev in ledger["registrations"]
    }
    checks = {}
    for key, row in ledger["rows"].items():
        path = originals / key
        if row.get("unresolved"):
            require(
                not (path / "result.json").exists()
                and digest(json_bytes(load(path / "run.json"))) == row["run_hash"],
                "Changed interrupted request",
            )
            checks[key] = {
                "released_state_then": "blocked",
                "assessment": [],
                "calculated_against_final_evidence": {},
            }
            continue
        d = load(path / "result.json")
        require(digest(json_bytes(d)) == row["result_hash"], "Changed result")
        r = load(path / "run.json")
        steps = traces[key.split("/")[0]][key]
        tested = []
        for old, trace in zip(d.get("history", []), steps, strict=True):
            require(
                # The caller may add repair failures to the live dictionary
                # after recording history. Use the sealed, per-pass snapshot.
                trace["review"] == old["review"]
                and digest(trace["memo"].encode()) == old["reviewed_sha256"],
                "Assessment drift",
            )
            defects = workflow.assess(
                trace["memo"],
                trace["blocks"],
                trace["issues"],
                trace["needs"],
                workflow.Review.model_validate(trace["review"]),
                trace["calculations"],
            )
            tested.append(
                {
                    "saved_workflow": sorted(old["failures"]),
                    "now": sorted(defects),
                    "caller_updated_after_snapshot": trace["defects"]
                    != old["failures"],
                }
            )
        math = {}
        if "research.arithmetic" in r["calls"] and d.get("evidence"):
            ops = []
            for stage in ("research.arithmetic", "research.arithmetic_repair"):
                if stage not in r["calls"]:
                    continue
                op = r["calls"][stage]["output"]
                ops += calculations.Plan.model_validate_json(op).operations
                values, errors = calculations.compile_plan(
                    ops, d["evidence"], workflow.Task(d["question"], d["cutoff"]).rule
                )
                math[stage] = {
                    "values": {k: [v["value"], v["unit"]] for k, v in values.items()},
                    "rejected": sorted(errors),
                }
        checks[key] = {
            "released_state_then": d["state"],
            "assessment": tested,
            "calculated_against_final_evidence": math,
        }
    return {
        "scope": "Fixed inputs and original quotations only. No new author, refreshed compiler issues or semantic review. Later searches can add evidence to the arithmetic packet. Historical grades remain locked.",
        "slots": checks,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("originals", type=Path)
    parser.add_argument("records", type=Path)
    args = parser.parse_args()
    offline()
    ledger = load(preparation_spend.BASE / "quality-receipts.json")
    print(json_bytes(repeat(ledger, args.originals, args.records)).decode(), end="")
