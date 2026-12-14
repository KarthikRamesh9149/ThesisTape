"""Blind the registered reports, seal the reader's marks, then reveal later outcomes."""

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

from scripts.run_checkpoint import own_run, publish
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


def grading_material(reveal, data=None):
    data = study.DATA if data is None else data
    grading = isolated(transfer_grade)
    questions = json.loads((data / "questions.json").read_bytes())
    rubric = json.loads((data / "rubric.json").read_bytes())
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
        outcomes = json.loads((data / "outcomes.json").read_bytes())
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


def terminal_reports(folder=None, data=None):
    folder = study.FOLDER if folder is None else folder
    data = study.DATA if data is None else data
    with own_run(folder):
        plan = json.loads((folder / "registration.json").read_bytes())
        started = json.loads((folder / "started.json").read_bytes())
        admission = json.loads((data / "admission.json").read_bytes())
        registration = plan["registration"]
        tickets = plan["assignments"]
        params = {
            k: v for k, v in plan.items() if k not in {"registration", "assignments"}
        }
        bare = [{k: v for k, v in t.items() if k != "registration"} for t in tickets]
        events = json.loads((data / "questions.json").read_bytes())
        expected = {
            (item["case"], arm) for item in events for arm in ("single", "team")
        }
        files = {"rubric.json", "questions.json", "protocol.md"}
        files.update({"outcomes.json", "sources.lock.json"} & params["files"].keys())
        if (
            len(tickets) != len(expected)
            or {(t["event"], t["arm"]) for t in tickets} != expected
            or digest(json_bytes(params)) != registration
            or digest(json_bytes(bare)) != params["assignments_sha256"]
            or study.binding(plan, started) != admission
            or any(
                params["files"][name] != digest((data / name).read_bytes())
                for name in files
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
                raise ValueError("The original terminal decisions are required")
            key, charge = test_spend._charge(target, folder.parents[1])
            if archived.get(key) != charge:
                raise ValueError("Terminal report lacks its archived charge evidence")
            result = checkpoint.terminal_result(target, record)
            memo = (
                release(result) if result["state"] in {"complete", "qualified"} else ""
            )
            material[(t["event"], t["arm"])] = (result["state"], memo)
        return material


def reports(folder=None, data=None):
    return {key: memo for key, (_, memo) in terminal_reports(folder, data).items()}


def grade(action, directory, sheet, *, folder=None, data=None, decision=None):
    terminal = terminal_reports(folder, data)
    result = {key: memo for key, (_, memo) in terminal.items()}
    grader = grading_material(action == "score", data)
    if action == "blind":
        grader.prepare(directory, result)
        print(f"{len(result)} blinded reports ready")
    else:
        if sheet is None:
            raise ValueError("A completed grade sheet is required")
        raw = sheet.read_bytes()
        sealed = directory / "operator/signed-grades.json"
        if action == "score" and (not sealed.is_file() or sealed.read_bytes() != raw):
            raise ValueError("Seal the original sheet before inspecting outcomes")
        try:
            scored = grader.score(directory, raw, result)
        except GradesSealed:
            print("Sealed grade SHA-256", digest(raw))
        else:
            if decision is not None:
                advancement = decision(
                    scored, {key: state for key, (state, _) in terminal.items()}
                )
                publish(
                    directory / "operator/advancement.json", json_bytes(advancement)
                )
                scored = {**scored, "advancement": advancement}
            print(json_bytes(scored).decode(), end="")
            return scored


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("blind", "seal", "score"))
    cli.add_argument("directory", type=Path)
    cli.add_argument("--sheet", type=Path)
    args = cli.parse_args()
    offline()
    grade(args.action, args.directory, args.sheet)


if __name__ == "__main__":
    main()
