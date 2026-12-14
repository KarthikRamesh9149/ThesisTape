"""Prepare an arm-blind reader packet and join realized outcomes after sealing the reader's sheet."""

import argparse
import hashlib
import hmac
import json
import os
import tempfile
from pathlib import Path
from statistics import mean

from scripts.run_checkpoint import own_run, publish
from scripts.sol_baseline import json_bytes

from ..workflow import release
from . import transfer_study as study

FORECAST_ITEMS = (
    "Explicit comparable base call and horizon",
    "Plausible mechanism grounded in cutoff evidence",
    "Observable signal and how it changes the call",
)
OPTIONS = {
    "airline": ["below", "within", "above"],
    "cpi": ["smaller", "equal", "larger"],
    "retail": ["positive", "flat", "negative"],
}


def assemble(root=study.RUN, cache=study.CACHE):
    tickets = study.plan()["assignments"]
    cases = {r["id"]: r for r in study.locked("agent.json")["cases"]}
    output = {}
    with own_run(root):
        for row in tickets:
            key = (row["case"], row["arm"])
            folder = root / key[0] / key[1]
            _, result, _ = study.restore(
                folder, row, study.corpus(cases[key[0]], cache / "agent")
            )
            if result is None:
                raise ValueError("All six decisions must be terminal before grading")
            output[key] = (
                release(result) if result["state"] in {"complete", "qualified"} else ""
            )
    return output


def packet(results, secret):
    cases = {r["id"]: r for r in study.locked("agent.json")["cases"]}
    criteria = {r["id"]: r["pre"] for r in study.locked("rubric.json")["cases"]}
    if len(secret) < 16 or set(results) != {
        (case, arm) for case in cases for arm in ("single", "team")
    }:
        raise ValueError("An anonymization key and all six results are required")
    mapping, reports, blank = {}, {}, {}
    for (cid, arm), memo in results.items():
        token = hmac.new(secret, f"{cid}/{arm}".encode(), hashlib.sha256).hexdigest()[
            :20
        ]
        mapping[token] = [cid, arm]
        case = cases[cid]
        reports[token] = {
            "question": case["question"],
            "cutoff": case["cutoff"],
            "memo": memo,
            "source": case["source"]["url"],
            "pre": [
                {"criterion": g["criterion"], "page": g["page"]} for g in criteria[cid]
            ],
            "forward_process": list(FORECAST_ITEMS),
            "direction_options": [*OPTIONS[cid], "unclear"],
        }
        blank[token] = {
            "pre": [{"points": None, "quote": ""} for _ in criteria[cid]],
            "forward_process": [{"points": None, "quote": ""} for _ in FORECAST_ITEMS],
            "direction": "unclear",
            "direction_quote": "",
        }
    return dict(sorted(reports.items())), dict(sorted(blank.items())), mapping


def prepare(directory, results):
    directory.parent.mkdir(parents=True, exist_ok=True)
    if directory.exists():
        raise ValueError("Blind packet directory already exists")
    with tempfile.TemporaryDirectory(dir=directory.parent) as tmp:
        stage = Path(tmp) / "packet"
        operator, reader = stage / "operator", stage / "reader"
        operator.mkdir(mode=0o700, parents=True)
        reader.mkdir()
        secret = os.urandom(32)
        reports, sheet, _ = packet(results, secret)
        publish(operator / "blind.key", secret)
        publish(reader / "reports.json", json_bytes(reports))
        publish(reader / "sheet.json", json_bytes(sheet))
        stage.rename(directory)


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate field in blind grades")
    return dict(pairs)


def score(directory, raw, results):
    operator = directory / "operator"
    reports, blank, mapping = packet(results, (operator / "blind.key").read_bytes())
    if (directory / "reader/reports.json").read_bytes() != json_bytes(reports) or (
        directory / "reader/sheet.json"
    ).read_bytes() != json_bytes(blank):
        raise ValueError("Original reader material changed")
    sheets = json.loads(raw, object_pairs_hook=unique)
    if sheets.keys() != reports.keys():
        raise ValueError("Missing or extra reader IDs")
    checked = {}
    for token, sheet in sheets.items():
        reference = reports[token]
        if sheet.keys() != blank[token].keys():
            raise ValueError("Invalid grading schema")
        scores = {}
        for group in ("pre", "forward_process"):
            marks = sheet[group]
            if not isinstance(marks, list) or len(marks) != len(reference[group]):
                raise ValueError("Incorrect number of reader marks")
            for mark in marks:
                if (
                    mark.keys() != {"quote", "points"}
                    or type(mark["points"]) not in {int, float}
                    or mark["points"] not in (0, 0.5, 1)
                    or not isinstance(mark["quote"], str)
                    or (mark["points"] and len(mark["quote"].strip()) < 6)
                    or mark["quote"] not in reference["memo"]
                ):
                    raise ValueError("Invalid mark or missing verbatim report evidence")
            scores[group] = mean(m["points"] for m in marks)
        direction = sheet["direction"]
        quote = sheet["direction_quote"]
        if (
            direction not in reference["direction_options"]
            or not isinstance(quote, str)
            or quote not in reference["memo"]
            or (direction != "unclear" and len(quote.strip()) < 6)
        ):
            raise ValueError("Direction lacks valid report evidence")
        checked[token] = {**scores, "direction": direction}
    with own_run(operator):
        seal = operator / "signed-grades.json"
        if seal.exists() and seal.read_bytes() != raw:
            raise ValueError("A different reader sheet is already sealed")
        if not seal.exists():
            publish(seal, raw)
        outcomes = {
            c["id"]: c["outcome"]["verdict"]
            for c in study.locked("grading.json")["cases"]
        }
        rows = []
        for token, grade in checked.items():
            cid, arm = mapping[token]
            rows.append(
                {
                    "case": cid,
                    "arm": arm,
                    **grade,
                    "realized": int(grade["direction"] == outcomes[cid]),
                }
            )
        summary = {
            arm: {
                m: mean(r[m] for r in rows if r["arm"] == arm)
                for m in ("pre", "forward_process", "realized")
            }
            for arm in ("single", "team")
        }
        result = {
            "assignments": sorted(rows, key=lambda r: (r["case"], r["arm"])),
            "arm_means": summary,
            "sealed_sha256": study.digest(raw),
            "official_score": False,
        }
        publish(operator / "comparison.json", json_bytes(result))
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "score"])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--graded-sheet", type=Path)
    args = parser.parse_args()
    from ..__main__ import offline

    offline()
    results = assemble()
    if args.action == "prepare":
        prepare(args.directory, results)
    elif args.graded_sheet:
        print(
            json.dumps(
                score(args.directory, args.graded_sheet.read_bytes(), results), indent=2
            )
        )
    else:
        parser.error("Scoring requires --graded-sheet")


if __name__ == "__main__":
    main()
