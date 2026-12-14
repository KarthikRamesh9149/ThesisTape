"""Evaluate distinct prospective requests and historical context on a reserved set."""

import argparse
import json
from pathlib import Path

from scripts.sol_baseline import json_bytes

from .. import consequences, coverage, workflow
from ..__main__ import offline
from ..evidence import digest
from . import consequence_study as study
from . import consequence_transfer as previous

BASELINE = study.DATA / "scope-baseline.json"
LABELS = study.DATA / "scope-labels.json"
REPLICATION_BASELINE = study.DATA / "scope-replication-baseline.json"
REPLICATION_LABELS = study.DATA / "scope-replication-labels.json"
FROZEN = {
    BASELINE.name: "f228653deb160995c5b6b8f7bcba25ec893724ee88ed8dba22b3da56543fa48c",
    LABELS.name: "4c182f0b9d91a66296c066b5a7af42e0d2652899dcf161c78a50758fb52b64d0",
    REPLICATION_BASELINE.name: "78fc456d75f029876fb7735f9125fa0efeafd0f6e4ecf5e65562c57ab9942b8b",
    REPLICATION_LABELS.name: "e84ef19d86b38bd42530f0e9530285aac6a8d372a66793909759d1ffe6aa44da",
}


def frozen(path):
    raw = path.read_bytes()
    if digest(raw) != FROZEN[path.name]:
        raise ValueError("The sealed forecast study file changed: " + path.name)
    return json.loads(raw)


def enrolled(questions, replication=False):
    return (
        study.ordered(questions)[232:280]
        if replication
        else study.ordered(questions)[184:232]
    )


def capture(questions, replication=False):
    routes = {}
    for row in enrolled(questions, replication):
        task = workflow.Task(row["question"], row["cutoff"])
        needs = study.input_needs(task, None)
        chosen = consequences.obligations(task.question, task.cutoff, needs)
        question = " ".join(task.question.split()).casefold()
        if not chosen.keys() <= needs.keys() or any(
            fragment.casefold() not in question
            for cue in chosen.values()
            for fragment in cue.split(" … ")
        ):
            raise ValueError("Forecast selection escaped its original question")
        routes[row["task_id"]] = chosen
    return {
        "public_sha256": study.PUBLIC_SHA,
        "routing_sha256": digest(Path(consequences.__file__).read_bytes()),
        "clauses_sha256": digest(Path(coverage.__file__).read_bytes()),
        "routes": routes,
    }


def read_labels(questions, replication=False):
    source = REPLICATION_LABELS if replication else LABELS
    labels = frozen(source)
    rows = enrolled(questions, replication)
    if [r["task_id"] for r in rows] != [lab["task_id"] for lab in labels]:
        raise ValueError("Reserved question order changed")
    for row, lab in zip(rows, labels, strict=True):
        targets, past = lab["targets"], lab["historical_spans"]
        if (
            lab["label"] not in {"projected", "as_of", "ambiguous"}
            or (lab["label"] == "projected") != bool(targets)
            or len(set(targets + past)) != len(targets) + len(past)
            or any(not s or s not in row["question"] for s in targets + past)
        ):
            raise ValueError("Unresolved label in " + row["task_id"])
    return labels


def measure(labels, routes):
    if routes.keys() != {lab["task_id"] for lab in labels}:
        raise ValueError("Router did not return all reserved cases")
    result = {}
    for lab in labels:
        cues = routes[lab["task_id"]]
        result[lab["task_id"]] = {
            "label": lab["label"],
            "routed": bool(cues),
            "missed": [t for t in lab["targets"] if not study.covered(t, cues)],
            "past_in_forecast": [
                s for s in lab["historical_spans"] if study.covered(s, cues)
            ],
        }
    targets = sum(len(lab["targets"]) for lab in labels)
    rows = result.values()
    return result, {
        "projected_questions": sum(r["label"] == "projected" for r in rows),
        "fully_covered_projected": sum(
            r["label"] == "projected" and not r["missed"] for r in rows
        ),
        "targets": targets,
        "targets_covered": targets - sum(len(r["missed"]) for r in rows),
        "as_of_questions": sum(r["label"] == "as_of" for r in rows),
        "as_of_routed": sum(r["label"] == "as_of" and r["routed"] for r in rows),
        "historical_spans": sum(len(lab["historical_spans"]) for lab in labels),
        "historical_spans_forwarded": sum(len(r["past_in_forecast"]) for r in rows),
        "ambiguous_questions": sum(r["label"] == "ambiguous" for r in rows),
        "ambiguous_routed": sum(
            r["label"] == "ambiguous" and r["routed"] for r in rows
        ),
    }


def score(questions, replication=False):
    comparator = REPLICATION_BASELINE if replication else BASELINE
    label_file = REPLICATION_LABELS if replication else LABELS
    baseline = frozen(comparator)
    current = capture(questions, replication)
    if (
        current["public_sha256"] != baseline["public_sha256"]
        or current["clauses_sha256"] != baseline["clauses_sha256"]
    ):
        raise ValueError("Frozen inputs differ between methods")
    labels = read_labels(questions, replication)
    old_rows, before = measure(labels, baseline["routes"])
    new_rows, after = measure(labels, current["routes"])
    previous_run = json.loads(
        (previous.ROOT / "research/consequence-transfer.json").read_bytes()
    )
    plans = json.loads((study.DATA / "plans.json").read_bytes())
    result = {
        "scope": "Question-only routing on 48 reserved public prompts. The developer labeled the questions. The earlier 64 cases and 24 saved production plans are development checks. No finished report was generated or graded.",
        "labels_sha256": digest(label_file.read_bytes()),
        "comparator_sha256": digest(comparator.read_bytes()),
        "candidate_routes_sha256": digest(json_bytes(current)),
        "before": before,
        "after": after,
        "changed": [k for k in new_rows if new_rows[k] != old_rows[k]],
        "cases": {
            key: {"before": old_rows[key], "after": row}
            for key, row in new_rows.items()
        },
        "passes_scope_check": after["targets_covered"] > before["targets_covered"]
        and after["as_of_routed"] <= before["as_of_routed"]
        and after["historical_spans_forwarded"] <= before["historical_spans_forwarded"],
        "development": {
            "previous_64": {
                "before": previous_run["counts"],
                "after": previous.measure(questions)["counts"],
            },
            "sealed_24_plans": {
                "before": previous_run["replications"]["paid_plans"]["candidate"],
                "after": study.study(questions, "validation", plans)["counts"][
                    "candidate"
                ],
            },
        },
        "new_provider_calls": 0,
    }
    if replication:
        result["scope"] = (
            "Question-only confirmation on 48 separately reserved public prompts. "
            "The developer labeled the prompts before opening either set of routes. "
            "The first 48 and earlier studies are development data. No report was generated or graded."
        )
        result["router_sha256"] = current["routing_sha256"]
        result["development"]["previous_48"] = score(questions)["after"]
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("questions", type=Path)
    cli.add_argument("--replication", action="store_true")
    cli.add_argument(
        "--capture",
        action="store_true",
        help="Save question-only routes without loading labels.",
    )
    args = cli.parse_args()
    offline()
    print(
        json_bytes(
            (capture if args.capture else score)(args.questions, args.replication)
        ).decode(),
        end="",
    )
