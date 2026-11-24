"""Operator CLI for blinded human grades after the four funded pairs finish."""

import argparse
import json
import os
from pathlib import Path

from scripts.run_checkpoint import load, publish
from scripts.sol_baseline import json_bytes
from scripts.team_meter import verify_ledger

from ..evidence import ROOT, digest
from ..pilot import schedule
from .checks import blind_packets
from .scoring import aggregate, score_sheets

RUNS = ROOT.parents[1] / "runs/financegym-v2/paired"


def assemble(root=RUNS):
    results, costs = {}, {}
    for ticket in schedule():
        key = (ticket["case"], ticket["arm"])
        folder = root / key[0] / key[1]
        record = load(folder / "run.json")
        if record["ticket"] != ticket or record["state"] not in {
            "complete",
            "qualified",
            "failed",
            "withheld",
        }:
            raise ValueError("Pending or unregistered assignment")
        cost, pending = verify_ledger(record, partial=record["state"] == "failed")
        if pending:
            raise ValueError("Unreconciled assignment")
        result = load(folder / "result.json")
        if (
            result["state"] != record["state"]
            or digest(json_bytes(result)) != record["result_sha256"]
        ):
            raise ValueError("Final research state differs from receipt")
        results[key] = result
        costs[key] = str(cost)
    return results, costs


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("step", choices=["prepare", "score"])
    p.add_argument("directory", type=Path)
    p.add_argument("--graded-sheet", type=Path)
    a = p.parse_args()
    results, costs = assemble()
    grading = a.directory / "reader"
    private = a.directory / "operator"
    if a.step == "prepare":
        a.directory.mkdir(exist_ok=False, parents=True, mode=0o700)
        grading.mkdir()
        private.mkdir(mode=0o700)
        key = os.urandom(32)
        packets, mapping = blind_packets(results, key)
        publish(private / "blind.key", key)
        publish(grading / "reports.json", json_bytes(packets))
        publish(grading / "sheet.json", json_bytes(score_sheets(packets, mapping)))
        print("Prepared blinded reports and scoring sheet.")
    else:
        if not a.graded_sheet:
            p.error("score requires --graded-sheet")
        packets, mapping = blind_packets(results, (private / "blind.key").read_bytes())
        if load(grading / "reports.json") != packets:
            raise ValueError("Blinded report packet changed since export")
        raw = a.graded_sheet.read_bytes()
        seal = private / "signed-grades.json"
        if seal.exists() and seal.read_bytes() != raw:
            raise ValueError(
                "A different grade sheet already has an outcome comparison"
            )
        scored = aggregate(
            packets,
            mapping,
            json.loads(raw),
            {k: costs[(v["case"], v["arm"])] for k, v in mapping.items()},
        )
        publish(seal, raw)
        publish(
            private / "comparison.json",
            json_bytes({**scored, "file_sha256": digest(raw)}),
        )
        print(json.dumps(scored["paired"], indent=2))


if __name__ == "__main__":
    main()
