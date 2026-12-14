"""Blind the two unseeded diagnostic reports and seal grades before revealing outcomes."""

import argparse
import json
import tempfile
from pathlib import Path
from statistics import mean

from scripts.run_checkpoint import own_run, publish
from scripts.sol_baseline import json_bytes

from .. import batch, checkpoint, test_spend, web_pilot
from ..workflow import release
from . import web_holdout_study as study
from .transfer_grade import FORECAST_ITEMS, unique

GROUPS = ("pre", "forward_process")


def reader(root):
    plan = study.prepare()
    folder = root / "nov26" / study.RUN_NAME
    if not (folder / "registration.json").exists():
        raise ValueError("No registered web run is available")
    with own_run(folder):
        web_pilot._registration(folder, plan)
        records, _ = web_pilot._inspection(folder, plan, web_pilot._started(folder))
        summary = web_pilot._summary(plan, records)
        if not summary["stopped_on"] and any(
            r["state"] not in checkpoint.TERMINAL for r in records
        ):
            raise ValueError("Both reports must be terminal unless the stop rule fired")
        rubric = study.locked("grader/rubric.json")
        public = {}
        for t, r in zip(plan["assignments"], records, strict=True):
            entry = rubric[t["case"]]
            memo = ""
            if r["state"] in {"complete", "qualified"}:
                _, result = batch._restore(
                    folder, t, batch._session(folder, t, batch.ExportSession)
                )
                memo = release(result)
            public[t["case"]] = {
                "question": t["question"],
                "cutoff": t["cutoff"],
                "memo": memo,
                "source": entry["source"]["url"],
                "pre": [
                    {"criterion": c["criterion"], "page": c["page"]}
                    for c in entry["items"]
                ],
                "forward_process": list(FORECAST_ITEMS),
                "directions": entry["direction_options"],
            }
        return public


def blank(reports):
    return {
        k: {
            **{
                group: [{"points": None, "quote": ""} for _ in r[group]]
                for group in GROUPS
            },
            "direction": "unclear",
            "direction_quote": "",
        }
        for k, r in reports.items()
    }


def packet(dest, reports):
    if dest.exists():
        raise ValueError("Blind packet already exists")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        staging = Path(temp) / "packet"
        (staging / "operator").mkdir(mode=0o700, parents=True)
        (staging / "reader").mkdir()
        publish(staging / "reader/reports.json", json_bytes(reports))
        publish(staging / "reader/sheet.json", json_bytes(blank(reports)))
        staging.rename(dest)


def score(dest, reports, raw):
    if (dest / "reader/reports.json").read_bytes() != json_bytes(reports) or (
        dest / "reader/sheet.json"
    ).read_bytes() != json_bytes(blank(reports)):
        raise ValueError("Reader packet differs from the registered output")
    grades = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(grades, dict) or set(grades) != set(reports):
        raise ValueError("All enrolled cases are required")
    marked = {}
    for case, r in reports.items():
        g = grades[case]
        gradeset = blank({case: r})[case]
        if not isinstance(g, dict) or set(g) != set(gradeset):
            raise ValueError("Invalid grade sheet")
        row = {}
        for group in GROUPS:
            marks = g[group]
            if not isinstance(marks, list) or len(marks) != len(r[group]):
                raise ValueError("Invalid grading denominator")
            for v in marks:
                if (
                    not isinstance(v, dict)
                    or set(v) != {"quote", "points"}
                    or type(v["points"]) not in (float, int)
                    or v["points"] not in (0, 0.5, 1)
                    or not isinstance(v["quote"], str)
                    or v["quote"] not in r["memo"]
                    or (v["points"] and len(v["quote"].strip()) < 6)
                ):
                    raise ValueError(
                        "Positive marks require a supporting report passage"
                    )
            row[group] = mean(v["points"] for v in marks)
        dq = g["direction_quote"]
        if (
            g["direction"] not in r["directions"]
            or not isinstance(dq, str)
            or dq not in r["memo"]
            or (g["direction"] != "unclear" and len(dq.strip()) < 6)
        ):
            raise ValueError("Extracted forecast direction lacks evidence")
        marked[case] = {**row, "direction": g["direction"]}
    operator = dest / "operator"
    with own_run(operator):
        seal = operator / "signed-grades.json"
        if seal.exists() and seal.read_bytes() != raw:
            raise ValueError("A different grade has been sealed")
        if not seal.exists():
            publish(seal, raw)
        outcomes = study.locked("grader/outcomes.json")
        for case, mark in marked.items():
            mark["realized"] = int(mark["direction"] == outcomes[case]["verdict"])
        result = {
            "cases": marked,
            "mean": {
                g: mean(r[g] for r in marked.values()) for g in (*GROUPS, "realized")
            },
            "sealed_sha256": study.digest(raw),
            "official_score": False,
        }
        publish(operator / "comparison.json", json_bytes(result))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("prepare", "score"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--graded-sheet", type=Path)
    args = parser.parse_args()
    study.offline()
    reports = reader(test_spend.RUNS)
    if args.step == "prepare":
        packet(args.directory, reports)
    elif args.graded_sheet:
        print(
            json.dumps(
                score(args.directory, reports, args.graded_sheet.read_bytes()), indent=2
            )
        )
    else:
        parser.error("Supply a completed copy with --graded-sheet")


if __name__ == "__main__":
    main()
