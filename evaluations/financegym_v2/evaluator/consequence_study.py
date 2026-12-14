"""Compare forecast routing on fixed public questions and optionally on saved production plans."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from .. import consequences, coverage, forecasting, workflow

DATA = Path(__file__).with_name("consequence_routing")
PUBLIC_SHA = "1be781afd34abff47c3ebeb452ed9e46a23b94c087c69b9cfbd3a58d21193fac"


def ordered(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PUBLIC_SHA:
        raise ValueError("Public question bytes changed")
    rows = [json.loads(line) for line in raw.splitlines()]
    if len(rows) != len({r["task_id"] for r in rows}) or len(rows) != 400:
        raise ValueError("Public question identity changed")
    return sorted(
        rows,
        key=lambda r: hashlib.sha256(
            ("thesistape-forward-routing-1/" + r["task_id"]).encode()
        ).hexdigest(),
    )


def samples(path):
    return ordered(path)[:120]


def input_needs(task, saved):
    if saved is None:
        return {
            f"R{i}": SimpleNamespace(anchor=c, question=c)
            for i, c in enumerate(coverage.clauses(task.question) or [task.question], 1)
        }
    if saved["status"] != "valid":
        return {}
    plan = workflow.Plan.model_validate(saved["plan"])
    needs = workflow.needs_for(task, plan)
    return {} if workflow.supply_missing(task, needs) else needs


def covered(phrase, routes):
    # Credit only a contiguous original target phrase. Two obligations cannot
    # be stitched together to manufacture a match.
    return any(phrase.casefold() in v.casefold() for v in routes.values())


def study(path, split, saved=None):
    samples_ = samples(path)
    selections = {
        "development": slice(24),
        "validation": slice(24, 72),
        "confirmation": slice(72, 120),
    }
    rows = samples_[selections[split]]
    if saved is not None:
        rows = rows[:24]
        if split != "validation" or set(saved) != {r["task_id"] for r in rows}:
            raise ValueError("Planner enrolment differs from the registered questions")
    label_file = (
        "confirmation-labels.json" if split == "confirmation" else "labels.json"
    )
    labels = {
        r["task_id"]: r
        for r in json.loads((DATA / label_file).read_text())
        if r["split"] == split
    }
    values, counts = [], {"original": Counter(), "candidate": Counter()}
    for row in rows:
        key = row["task_id"]
        lab = labels[key]
        task = workflow.Task(row["question"], row["cutoff"])
        if not all(t in task.question for t in lab["targets"]):
            raise ValueError("Target does not resolve to the original question")
        needs = input_needs(task, None if saved is None else saved[key])
        original = {k: n.anchor for k, n in forecasting.targets(needs).items()}
        candidate = consequences.obligations(task.question, task.cutoff, needs)
        result = {"task_id": key, "label": lab["label"]}
        for method, routes in [("original", original), ("candidate", candidate)]:
            hit = [t for t in lab["targets"] if covered(t, routes)]
            counts[method][lab["label"] + "_total"] += 1
            counts[method][lab["label"] + "_routed"] += int(bool(routes))
            counts[method]["targets"] += len(lab["targets"])
            counts[method]["targets_covered"] += len(hit)
            result[method] = {"routed": bool(routes), "targets_covered": hit}
        values.append(result)
    return {
        "split": split,
        "mode": "production_plans" if saved is not None else "original_clauses",
        "questions": len(values),
        "counts": counts,
        "cases": values,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("questions", type=Path)
    parser.add_argument("split", choices=("development", "validation", "confirmation"))
    parser.add_argument("--plans", type=Path)
    args = parser.parse_args()
    plans = json.loads(args.plans.read_text()) if args.plans else None
    print(
        json.dumps(
            study(args.questions, args.split, plans), indent=2, ensure_ascii=False
        )
    )


if __name__ == "__main__":
    main()
