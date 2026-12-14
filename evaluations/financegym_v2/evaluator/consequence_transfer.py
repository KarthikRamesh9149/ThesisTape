"""Measure question-only forecast routing on a reserved public sample and sealed production plans."""

import argparse
import json
from pathlib import Path

from scripts.sol_baseline import json_bytes

from .. import consequences, workflow
from ..evidence import digest
from . import consequence_study as study

ROOT = Path(__file__).parent.parent
LABELS = study.DATA / "transfer-labels.json"
BASELINE = study.DATA / "transfer-baseline.json"
PREVIOUS_ROUTER = "344563c9c24afe334b0267bb41ad27afa4c4e5663798fd4755390dffde2c7302"
FROZEN_LABELS = "6e41a688d7a373e4753ce55d2f7c991303e1ebfc405592942a32f12609d6fc77"


def measure(questions):
    if (
        digest(questions.read_bytes()) != study.PUBLIC_SHA
        or digest(LABELS.read_bytes()) != FROZEN_LABELS
    ):
        raise ValueError("The public questions or preregistered labels changed")
    ranked = sorted(
        (json.loads(line) for line in questions.read_bytes().splitlines()),
        key=lambda r: digest(("thesistape-forward-routing-1/" + r["task_id"]).encode()),
    )[120:184]
    labels = json.loads(LABELS.read_bytes())
    if len(ranked) != 64 or [r["task_id"] for r in ranked] != [
        r["task_id"] for r in labels
    ]:
        raise ValueError("Transfer enrolment changed")
    cases = {}
    for r, lab in zip(ranked, labels, strict=True):
        task = workflow.Task(r["question"], r["cutoff"])
        if any(
            s not in task.question for s in [*lab["targets"], *lab["historical_spans"]]
        ):
            raise ValueError("A label is not verbatim in the question")
        routes = consequences.obligations(
            task.question, task.cutoff, study.input_needs(task, None)
        )
        cases[r["task_id"]] = {
            "label": lab["label"],
            "routed": bool(routes),
            "missing_targets": [
                s for s in lab["targets"] if not study.covered(s, routes)
            ],
            "historical_phrases_forwarded": [
                s for s in lab["historical_spans"] if study.covered(s, routes)
            ],
        }
    return {
        "router_sha256": digest(Path(consequences.__file__).read_bytes()),
        "labels_sha256": FROZEN_LABELS,
        "public_sha256": study.PUBLIC_SHA,
        "cases": cases,
        "counts": {
            "projected_questions": sum(
                c["label"] == "projected" for c in cases.values()
            ),
            "fully_covered_projected": sum(
                c["label"] == "projected" and not c["missing_targets"]
                for c in cases.values()
            ),
            "targets": sum(len(l["targets"]) for l in labels),
            "targets_covered": sum(
                len(l["targets"]) - len(cases[l["task_id"]]["missing_targets"])
                for l in labels
            ),
            "as_of_questions": sum(c["label"] == "as_of" for c in cases.values()),
            "as_of_routed": sum(
                c["label"] == "as_of" and c["routed"] for c in cases.values()
            ),
            "historical_phrases": sum(len(l["historical_spans"]) for l in labels),
            "historical_phrases_forwarded": sum(
                len(c["historical_phrases_forwarded"]) for c in cases.values()
            ),
            "ambiguous_questions": sum(
                c["label"] == "ambiguous" for c in cases.values()
            ),
            "ambiguous_routed": sum(
                c["label"] == "ambiguous" and c["routed"] for c in cases.values()
            ),
        },
    }


def compare(questions, current):
    previous = json.loads(BASELINE.read_bytes())
    if (
        previous["router_sha256"] != PREVIOUS_ROUTER
        or previous["labels_sha256"] != current["labels_sha256"]
        or previous["cases"].keys() != current["cases"].keys()
    ):
        raise ValueError("Baseline does not match the registered comparator")
    before, after = previous["counts"], current["counts"]
    plans = json.loads((study.DATA / "plans.json").read_bytes())
    repeat = {}
    for label, split, saved, prior in (
        (
            "previous_confirmation",
            "confirmation",
            None,
            "consequence-confirmation.json",
        ),
        ("paid_plans", "validation", plans, "consequence-planner-results.json"),
    ):
        old = json.loads((ROOT / "research" / prior).read_bytes())
        new = study.study(questions, split, saved)
        if [r["task_id"] for r in old["cases"]] != [r["task_id"] for r in new["cases"]]:
            raise ValueError("Different enrolled questions")
        repeat[label] = {
            name: row["counts"]["candidate"]
            for name, row in (("baseline", old), ("candidate", new))
        }
    return {
        **current,
        "baseline": before,
        "baseline_sha256": digest(BASELINE.read_bytes()),
        "passes_routing_gate": after["targets_covered"] > before["targets_covered"]
        and after["as_of_routed"] <= before["as_of_routed"]
        and after["historical_phrases_forwarded"]
        <= before["historical_phrases_forwarded"],
        "changed_cases": [
            k for k, v in current["cases"].items() if v != previous["cases"][k]
        ],
        "replications": repeat,
        "new_provider_calls": 0,
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("questions", type=Path)
    cli.add_argument("--baseline", action="store_true")
    args = cli.parse_args()
    current = measure(args.questions)
    if args.baseline and current["router_sha256"] != PREVIOUS_ROUTER:
        raise ValueError("Reproduce the baseline at the frozen router revision")
    print(
        json_bytes(
            current if args.baseline else compare(args.questions, current)
        ).decode(),
        end="",
    )


if __name__ == "__main__":
    main()
