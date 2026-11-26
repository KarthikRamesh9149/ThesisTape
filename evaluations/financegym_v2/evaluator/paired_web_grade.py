"""Blind the four registered reports, seal the reader's marks, then reveal later outcomes."""

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

from scripts.run_checkpoint import own_run
from scripts.sol_baseline import json_bytes

from .. import checkpoint, test_spend
from ..__main__ import offline
from ..evidence import digest
from ..workflow import release
from . import paired_web_test as study
from . import transfer_grade
from .final_web_holdout import isolated


class GradesSealed(Exception):
    """The original grader has saved a complete sheet and is about to access outcomes."""


def grading_material(reveal):
    grading = isolated(transfer_grade)
    questions = json.loads((study.DATA / "questions.json").read_bytes())
    rubric = json.loads((study.DATA / "rubric.json").read_bytes())
    grading.OPTIONS = {case: r["directions"] for case, r in rubric.items()}

    def locked(name):
        if name == "agent.json":
            return {
                "cases": [
                    {
                        **q,
                        "id": q["case"],
                        "source": {"url": rubric[q["case"]]["source"]},
                    }
                    for q in questions
                ]
            }
        if name == "rubric.json":
            return {
                "cases": [
                    {"id": q["case"], "pre": rubric[q["case"]]["pre"]}
                    for q in questions
                ]
            }
        if name != "grading.json":
            raise ValueError("Unknown grading input")
        if not reveal:
            raise GradesSealed
        outcomes = json.loads((study.DATA / "outcomes.json").read_bytes())
        if set(outcomes) != set(rubric):
            raise ValueError("Missing outcome source")
        for q in questions:
            row = outcomes[q["case"]]
            if (
                row["available"] <= q["cutoff"]
                or not row["source"].startswith("https://")
                or row["verdict"] not in [*rubric[q["case"]]["directions"], "none"]
            ):
                raise ValueError("Invalid outcome or evidence date")
        return {"cases": [{"id": c, "outcome": r} for c, r in outcomes.items()]}

    grading.study = SimpleNamespace(locked=locked, digest=digest)
    return grading


def reports():
    folder = study.FOLDER
    with own_run(folder):
        plan = json.loads((folder / "registration.json").read_bytes())
        started = json.loads((folder / "started.json").read_bytes())
        admission = json.loads((study.DATA / "admission.json").read_bytes())
        registration = plan["registration"]
        tickets = plan["assignments"]
        params = {
            k: v for k, v in plan.items() if k not in {"registration", "assignments"}
        }
        bare = [{k: v for k, v in t.items() if k != "registration"} for t in tickets]
        if (
            len(tickets) != 4
            or digest(json_bytes(params)) != registration
            or digest(json_bytes(bare)) != params["assignments_sha256"]
            or study.binding(plan, started) != admission
            or any(
                params["files"][name] != digest((study.DATA / name).read_bytes())
                for name in ("rubric.json", "questions.json", "protocol.md")
            )
        ):
            raise ValueError("The terminal reports differ from the admitted experiment")
        # Grading must stay available after the generation code moves on.
        # Authenticate the terminal artifact and its private receipts against the sealed ledger.
        archived = test_spend._archived(test_spend.ARCHIVE)
        material = {}
        for t in tickets:
            target = folder / t["case"] / t["arm"]
            record = checkpoint.saved_record(target, t)
            if (
                t["registration"] != registration
                or record is None
                or record["state"] not in checkpoint.TERMINAL
                or record["checkpoint_id"] != started[t["case"]]
            ):
                raise ValueError("The original four terminal decisions are required")
            key, charge = test_spend._charge(target, folder.parents[1])
            if archived.get(key) != charge:
                raise ValueError("Terminal report lacks its archived charge evidence")
            result = checkpoint.terminal_result(target, record)
            material[(t["event"], t["arm"])] = (
                release(result) if result["state"] in {"complete", "qualified"} else ""
            )
        return material


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("blind", "seal", "score"))
    cli.add_argument("directory", type=Path)
    cli.add_argument("--sheet", type=Path)
    args = cli.parse_args()
    offline()
    result = reports()
    grader = grading_material(args.action == "score")
    if args.action == "blind":
        grader.prepare(args.directory, result)
        print("Four blinded reports ready")
    else:
        if not args.sheet:
            cli.error("A completed grade sheet is required")
        raw = args.sheet.read_bytes()
        if (
            args.action == "score"
            and (args.directory / "operator/signed-grades.json").read_bytes() != raw
        ):
            raise ValueError("Seal the original sheet before inspecting outcomes")
        try:
            scored = grader.score(args.directory, raw, result)
        except GradesSealed:
            print("Sealed grade SHA-256", digest(raw))
        else:
            print(json_bytes(scored).decode(), end="")


if __name__ == "__main__":
    main()
