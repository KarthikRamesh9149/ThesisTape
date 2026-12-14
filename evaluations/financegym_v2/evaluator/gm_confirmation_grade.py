"""Grade the terminal GM confirmation using the original blind web-holdout rubric."""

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
from . import web_holdout_grade as original
from . import web_holdout_study as study

BINDING = "operator/gm-confirmation.json"


def _material(root, archive):
    from . import gm_confirmation

    ticket, state, memo = gm_confirmation.reader_row(root=root, archive=archive)
    plan = gm_confirmation.prepare()
    if (
        plan["assignments"] != [ticket]
        or ticket["case"] != "gm-ev"
        or ticket["registration"] != plan["registration"]
    ):
        raise ValueError(
            "Verified GM decision differs from its confirmation registration"
        )
    if state not in checkpoint.TERMINAL or not isinstance(memo, str):
        raise ValueError("A terminal GM decision is required before grading")
    if (state in {"complete", "qualified"}) != bool(memo.strip()) or (
        state in {"failed", "withheld"} and memo != ""
    ):
        raise ValueError("Report text disagrees with the terminal decision")
    key = ticket["case"]
    rubric = study.locked("grader/rubric.json")[key]
    reports = {
        key: {
            "question": ticket["question"],
            "cutoff": ticket["cutoff"],
            "memo": memo,
            "source": rubric["source"]["url"],
            "pre": [
                {"criterion": c["criterion"], "page": c["page"]}
                for c in rubric["items"]
            ],
            "forward_process": list(original.FORECAST_ITEMS),
            "directions": rubric["direction_options"],
        }
    }
    binding = {
        "study": "gm-confirmation",
        "registration": plan["registration"],
        "ticket_sha256": digest(json_bytes(ticket)),
        "state": state,
        "reports_sha256": digest(json_bytes(reports)),
        "sheet_sha256": digest(json_bytes(original.blank(reports))),
    }
    return reports, binding


def prepare(directory, *, root=test_spend.RUNS, archive=test_spend.ARCHIVE):
    if directory.exists() or directory.is_symlink():
        raise ValueError("Choose a new GM confirmation packet directory")
    reports, binding = _material(root, archive)
    directory.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=directory.parent) as tmp:
        stage = Path(tmp) / "packet"
        original.packet(stage, reports)
        publish(stage / BINDING, json_bytes(binding))
        stage.rename(directory)
    return {"packet": str(directory), "reports": len(reports)}


def score(directory, raw, *, root=test_spend.RUNS, archive=test_spend.ARCHIVE):
    reports, binding = _material(root, archive)
    if any(
        p.is_symlink() or not p.is_dir()
        for p in (directory, directory / "operator", directory / "reader")
    ):
        raise ValueError("Expected a local GM confirmation reader packet")
    if read_saved_file(directory / BINDING) != json_bytes(binding):
        raise ValueError("GM packet no longer matches the verified confirmation")
    for name, expected in (
        ("reports.json", reports),
        ("sheet.json", original.blank(reports)),
    ):
        if read_saved_file(directory / "reader" / name) != json_bytes(expected):
            raise ValueError("Reader packet differs from the verified GM report")
    operator = directory / "operator"
    signature = operator / "signed-grades.json"
    comparison = operator / "comparison.json"
    if (
        signature.is_symlink()
        or comparison.is_symlink()
        or (comparison.exists() and not signature.is_file())
    ):
        raise ValueError("Invalid prior GM grade artifacts")
    if comparison.exists():
        saved = json.loads(
            read_saved_file(comparison), object_pairs_hook=original.unique
        )
        if (
            not isinstance(saved, dict)
            or set(saved.get("cases", {})) != set(reports)
            or saved.get("sealed_sha256") != digest(read_saved_file(signature))
        ):
            raise ValueError("Existing comparison belongs to a different sealed study")
    return original.score(directory, reports, raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    subs.add_parser("prepare").add_argument("packet", type=Path)
    grading = subs.add_parser("score")
    grading.add_argument("packet", type=Path)
    grading.add_argument("--graded-sheet", type=Path, required=True)
    args = parser.parse_args()
    offline()
    result = (
        prepare(args.packet)
        if args.action == "prepare"
        else score(args.packet, read_saved_file(args.graded_sheet))
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
