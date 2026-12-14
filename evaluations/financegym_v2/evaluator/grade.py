"""Operator CLI for blinded human grades after the four funded pairs finish."""

import argparse
import json
import os
import tempfile
from pathlib import Path

from scripts.run_checkpoint import load, own_run, publish, sync_directory
from scripts.sol_baseline import json_bytes
from scripts.team_meter import Meter

from .. import checkpoint
from ..evidence import ROOT, digest
from ..pilot import schedule
from ..web_session import WebSession
from ..workflow import Task
from .checks import HERE, blind_packets
from .scoring import compare_grades, score_sheets, validate_grades

RUNS = ROOT.parents[1] / "runs/financegym-v2/paired"


def assemble(root=RUNS, source_mode="registered"):
    with own_run(root):
        return _assemble(root, source_mode)


def _assemble(root, source_mode):
    results, costs = {}, {}
    for ticket in schedule(source_mode):
        key = (ticket["case"], ticket["arm"])
        folder = root / key[0] / key[1]
        record = checkpoint.saved_record(folder, ticket)
        if record is None or record["state"] not in checkpoint.TERMINAL:
            raise ValueError("Pending or unregistered assignment")
        result, cost, _ = checkpoint.inspect(
            Meter(folder, record, None, continuing=True)
        )
        if source_mode == "public-web":
            source = WebSession(
                Task(ticket["question"], ticket["cutoff"]),
                folder.parent / ("web-" + ticket["arm"]),
            )
            checkpoint.replay(record, source, result)
        results[key] = result
        costs[key] = str(cost)
    return results, costs


def prepare(directory, results):
    directory.parent.mkdir(parents=True, exist_ok=True)
    if directory.exists():
        raise ValueError("Choose a fresh directory for the blind packet")
    with tempfile.TemporaryDirectory(dir=directory.parent) as temp:
        # Publish the mapping, reports and grading materials as one complete packet.
        staging = Path(temp) / "packet"
        private, reader = staging / "operator", staging / "reader"
        staging.mkdir(mode=0o700)
        private.mkdir(mode=0o700)
        reader.mkdir()
        key = os.urandom(32)
        packets, mapping = blind_packets(results, key)
        publish(private / "blind.key", key)
        publish(reader / "reports.json", json_bytes(packets))
        publish(reader / "sheet.json", json_bytes(score_sheets(packets, mapping)))
        publish(reader / "grading-guide.md", (HERE / "grading-guide.md").read_bytes())
        staging.rename(directory)
        sync_directory(directory.parent)


def seal_and_score(private, packets, mapping, raw, costs):
    def unique(pairs):
        decoded = dict(pairs)
        if len(decoded) != len(pairs):
            raise ValueError("Duplicate field in the graded sheet")
        return decoded

    with own_run(private):
        seal = private / "signed-grades.json"
        if seal.exists() and seal.read_bytes() != raw:
            raise ValueError("A different grade sheet is already sealed")
        sheets = json.loads(raw, object_pairs_hook=unique)
        grades = validate_grades(packets, mapping, sheets)
        if not seal.exists():
            publish(seal, raw)
        # The later-outcome comparison starts only after the exact reader file is durable.
        scored = compare_grades(mapping, grades, costs, digest(json_bytes(sheets)))
        publish(
            private / "comparison.json",
            json_bytes({**scored, "file_sha256": digest(raw)}),
        )
        return scored


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("step", choices=["prepare", "score"])
    p.add_argument("directory", type=Path)
    p.add_argument("--graded-sheet", type=Path)
    p.add_argument(
        "--source-mode", choices=("registered", "public-web"), default="registered"
    )
    a = p.parse_args(argv)
    results, costs = assemble(RUNS, a.source_mode)
    grading = a.directory / "reader"
    private = a.directory / "operator"
    if a.step == "prepare":
        prepare(a.directory, results)
        print("Prepared blinded reports and scoring sheet.")
    else:
        if not a.graded_sheet:
            p.error("score requires --graded-sheet")
        packets, mapping = blind_packets(results, (private / "blind.key").read_bytes())
        if load(grading / "reports.json") != packets:
            raise ValueError("Blinded report packet changed since export")
        raw = a.graded_sheet.read_bytes()
        scored = seal_and_score(
            private,
            packets,
            mapping,
            raw,
            {k: costs[(v["case"], v["arm"])] for k, v in mapping.items()},
        )
        print(json.dumps(scored["paired"], indent=2))


if __name__ == "__main__":
    main()
