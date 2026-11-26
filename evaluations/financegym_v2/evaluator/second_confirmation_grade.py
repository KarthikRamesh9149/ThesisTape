"""Blind and score one separately registered confirmation under the signed final study."""

import argparse
import json
import tempfile
from pathlib import Path

from scripts.disney_hulu_case import read_saved_file
from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes

from .. import checkpoint, test_spend
from ..__main__ import offline
from ..evidence import digest
from . import final_web_holdout

BINDING = "confirmation-provenance.json"


def _material(root, archive):
    from . import second_confirmation

    ticket, state, memo = second_confirmation.reader_row(root=root, archive=archive)
    plan = second_confirmation.prepare()
    study, grader = final_web_holdout.harness()
    cases = study.locked("questions.json")
    if (
        len(cases) != 2
        or len({c["id"] for c in cases}) != 2
        or (ticket["case"], ticket["question"], ticket["cutoff"])
        != (cases[1]["id"], cases[1]["question"], cases[1]["cutoff"])
        or plan["assignments"] != [ticket]
        or not ticket["registration"]
        or ticket["registration"] != plan["registration"]
    ):
        raise ValueError("Verified confirmation differs from its signed enrollment")
    if state not in checkpoint.TERMINAL or not isinstance(memo, str):
        raise ValueError("A terminal confirmation decision is required")
    if (state in {"complete", "qualified"} and not memo.strip()) or (
        state in {"failed", "withheld"} and memo != ""
    ):
        raise ValueError("Reader memo differs from the terminal release decision")
    case = ticket["case"]
    rubric = study.locked("grader/rubric.json")[case]
    reports = {
        case: {
            "question": ticket["question"],
            "cutoff": ticket["cutoff"],
            "memo": memo,
            "source": rubric["source"]["url"],
            "pre": [
                {"criterion": c["criterion"], "page": c["page"]}
                for c in rubric["items"]
            ],
            "forward_process": list(grader.FORECAST_ITEMS),
            "directions": rubric["direction_options"],
        }
    }
    binding = {
        "study": "second-confirmation",
        "registration": ticket["registration"],
        "ticket_sha256": digest(json_bytes(ticket)),
        "state": state,
        "reports_sha256": digest(json_bytes(reports)),
    }
    return reports, binding, grader


def blind(directory, *, root=test_spend.RUNS, archive=test_spend.ARCHIVE):
    if directory.exists() or directory.is_symlink():
        raise ValueError("Choose a fresh confirmation packet directory")
    reports, binding, grader = _material(root, archive)
    directory.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory.parent) as tmp:
        staging = Path(tmp) / "packet"
        grader.packet(staging, reports)
        publish(staging / "operator" / BINDING, json_bytes(binding))
        staging.rename(directory)
    return {"reader": str(directory / "reader"), "enrolled": 1}


def score(directory, raw, *, root=test_spend.RUNS, archive=test_spend.ARCHIVE):
    reports, binding, grader = _material(root, archive)
    operator, reader = directory / "operator", directory / "reader"
    if any(
        path.is_symlink() or not path.is_dir() for path in (directory, operator, reader)
    ):
        raise ValueError("Expected a local confirmation packet")
    if read_saved_file(operator / BINDING) != json_bytes(binding):
        raise ValueError("Packet differs from the verified confirmation")
    for name, expected in (
        ("reports.json", reports),
        ("sheet.json", grader.blank(reports)),
    ):
        if read_saved_file(reader / name) != json_bytes(expected):
            raise ValueError("Reader packet differs from the verified report")
    signature = operator / "signed-grades.json"
    comparison = operator / "comparison.json"
    if (
        signature.is_symlink()
        or comparison.is_symlink()
        or (comparison.exists() and not signature.is_file())
    ):
        raise ValueError("Invalid operator grading artifact")
    if comparison.exists():
        saved = json.loads(read_saved_file(comparison), object_pairs_hook=grader.unique)
        if (
            not isinstance(saved, dict)
            or set(saved.get("cases", {})) != set(reports)
            or saved.get("sealed_sha256") != digest(read_saved_file(signature))
        ):
            raise ValueError("Comparison differs from the sealed grade")
    result = grader.score(directory, reports, raw)
    return {
        "enrolled": len(result["cases"]),
        "mean": result["mean"],
        "sealed_sha256": result["sealed_sha256"],
        "official_score": result["official_score"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("blind", "score"):
        sub = commands.add_parser(action)
        sub.add_argument("directory", type=Path)
        if action == "score":
            sub.add_argument("--graded-sheet", type=Path, required=True)
    args = parser.parse_args()
    offline()
    result = (
        blind(args.directory)
        if args.action == "blind"
        else score(args.directory, read_saved_file(args.graded_sheet))
    )
    print(json_bytes(result).decode(), end="")


if __name__ == "__main__":
    main()
