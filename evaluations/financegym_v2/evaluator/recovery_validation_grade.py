"""Blind and grade the separate recovery child against the original frozen question rubric."""

import argparse
import tempfile
from pathlib import Path

from scripts.disney_hulu_case import CaseError, read_saved_file
from scripts.run_checkpoint import own_run, publish
from scripts.sol_baseline import json_bytes

from .. import checkpoint, test_spend
from ..__main__ import offline
from ..evidence import digest
from ..workflow import release
from . import final_web_holdout as final
from . import recovery_validation as validation
from .transfer_grade import FORECAST_ITEMS


def material(root, archive):
    plan, parent = validation.prepare()
    child, source = (
        root / "nov26" / validation.RUN_NAME,
        root / "nov26" / final.RUN_NAME,
    )
    if (
        not child.is_dir()
        or not source.is_dir()
        or any(p.is_symlink() for p in (root, child.parent, child, source))
    ):
        raise CaseError("Both the original and its independent recovery must exist")
    witness = archive.with_name("final-recovery-validation-admission.json")
    with own_run(child), own_run(source), test_spend.project_guard(root):
        info, job, _, _, _ = validation._inspect(
            root, archive, child, source, plan, parent, witness
        )
        if (
            job is None
            or job.result is None
            or job.result["state"] not in checkpoint.TERMINAL
        ):
            raise CaseError(
                "No final independently verified child decision is available to grade"
            )
        case = job.ticket["case"]
        memo = release(job.result) if job.result["state"] == "complete" else ""
        study, grader = final.harness()
        entry = study.locked("grader/rubric.json")[case]
        reports = {
            case: {
                "question": job.ticket["question"],
                "cutoff": job.ticket["cutoff"],
                "memo": memo,
                "source": entry["source"]["url"],
                "pre": [
                    {"criterion": r["criterion"], "page": r["page"]}
                    for r in entry["items"]
                ],
                "forward_process": list(FORECAST_ITEMS),
                "directions": entry["direction_options"],
            }
        }
        binding = {
            key: info[key]
            for key in (
                "registration",
                "original_result_sha256",
                "original_state",
                "selected",
                "state",
                "original_estimated_usd",
                "child_estimated_usd",
                "combined_estimated_usd",
                "child_generations",
                "verified_source_packet_sha256",
            )
        }
        binding.update(
            reader_memo_sha256=digest(memo.encode()),
            child_result_sha256=digest(json_bytes(job.result)),
            interpretation="One preselected independent recovery diagnostic. Original enrollment decisions and scores remain historical.",
        )
    return reports, binding, grader


def packet(dest, *, root=test_spend.RUNS, archive=test_spend.ARCHIVE):
    reports, binding, grader = material(root, archive)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        if dest.is_symlink() or any(
            read_saved_file(dest / name) != expected
            for name, expected in {
                "reader/reports.json": json_bytes(reports),
                "reader/sheet.json": json_bytes(grader.blank(reports)),
                "operator/recovery-provenance.json": json_bytes(binding),
            }.items()
        ):
            raise CaseError("Existing packet differs from the verified child")
    else:
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            staged = Path(tmp) / "packet"
            grader.packet(staged, reports)
            publish(
                staged / "operator" / "recovery-provenance.json", json_bytes(binding)
            )
            staged.rename(dest)
    return {"reader": str(dest / "reader"), "enrolled": len(reports)}


def score(dest, raw, *, root=test_spend.RUNS, archive=test_spend.ARCHIVE):
    reports, binding, grader = material(root, archive)
    if read_saved_file(dest / "operator" / "recovery-provenance.json") != json_bytes(
        binding
    ):
        raise CaseError(
            "Reader packet no longer refers to the same registered recovery"
        )
    return grader.score(dest, reports, raw)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="action", required=True)
    for command in ("blind", "score"):
        sub = commands.add_parser(command)
        sub.add_argument("directory", type=Path)
        if command == "score":
            sub.add_argument("--graded-sheet", type=Path, required=True)
    args = p.parse_args()
    offline()
    result = (
        packet(args.directory)
        if args.action == "blind"
        else score(args.directory, read_saved_file(args.graded_sheet))
    )
    print(json_bytes(result).decode(), end="")


if __name__ == "__main__":
    main()
