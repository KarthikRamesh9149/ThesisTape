"""Offline arithmetic conformance, exposure reconciliation and paired retrieval summaries."""

import argparse
from pathlib import Path
from statistics import mean

from scripts.run_checkpoint import load
from scripts.sol_baseline import json_bytes
from scripts.sol_provider import structured_text

from .. import preparation_spend, research_policy, workflow
from ..__main__ import offline
from ..evidence import digest
from . import contract_demo
from . import reader_panel as panel

AGGREGATE_SHA = "fcdbc8563cd787c9b57ed13e504db88ee478c69f12ced5f7f2f4a2818bfbb028"


def grade_check(aggregate):
    """Use only the reviewed, pinned standard-library arithmetic module in a no-network process."""
    raw = aggregate.read_bytes()
    if digest(raw) != AGGREGATE_SHA:
        raise ValueError("Review the changed public code before comparison")
    import runpy
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as clean:
        source = Path(clean) / "aggregate.py"
        source.write_bytes(raw)
        reference = runpy.run_path(str(source))
    three = [
        {"pre": [[4, 4, 4], [2, 3, 1]], "post": [[0, 0, 0]]},
        {"pre": [[0, 0, 0]], "post": [[0, 0, 0]]},
        {"pre": [[3, 2, 4]], "post": [[2, 1, 3], [2, 2, 2], [1, 0, 2]]},
    ]
    official = []
    for i, g in enumerate(three):
        sums = [g["pre"], g["post"], g["pre"] + g["post"]]
        data = {"question": str(i)}
        for axis, marks in zip(
            ["antecedent", "consequent", "total"], sums, strict=True
        ):
            data[axis + "_sum"] = sum(mean(x) for x in marks)
            data[axis + "_max"] = 4 * len(marks)
        official.append(data)
    comparisons = {}
    for local, ref in [
        ("pre", "antecedent"),
        ("post", "consequent"),
        ("overall", "total"),
    ]:
        baseline = ref + "_sum", ref + "_max"
        actual = panel.uncertainty([panel.question(g)[local] for g in three])
        if actual["mean"] != reference["macro"](official, *baseline) or tuple(
            actual["interval"]
        ) != reference["bootstrap_ci"](official, *baseline):
            raise ValueError("Public aggregation mismatch")
        comparisons[local] = actual
    left = {r["question"]: r["total_sum"] / r["total_max"] for r in official}
    right = dict(zip(left, [0, 0.25, 0.5], strict=True))
    paired = panel.paired(left, right)
    control = [
        {"question": k, "total_sum": v * 4, "total_max": 4} for k, v in right.items()
    ]
    if (paired["mean"], *paired["interval"]) != reference["paired_ci"](
        official, control
    ):
        raise ValueError("Paired interval differs")
    return {
        "scope": "Arithmetic fixtures only. No generated grades or hidden criteria.",
        "aggregate_sha256": AGGREGATE_SHA,
        "comparison": comparisons,
        "paired": paired,
        "public_undefined_skipped": reference["macro"]([{"total_max": 0}]) is None,
    }


def private_check(directory):
    task, _ = contract_demo.case()
    output = {}
    preparation_spend.report()
    for row in load(preparation_spend.BASE / "development-receipts.json")["calls"]:
        body = load(directory / (row["model"] + ".json"))
        if (
            digest(body["id"].encode()) != row["response_hash"]
            or {k: body[k] for k in row["provider"]} != row["provider"]
        ):
            raise ValueError("Receipt mismatch")
        needs = workflow.needs_for(
            task, workflow.Plan.model_validate_json(structured_text(body))
        )

        def counts(needs=needs):
            return {
                "jobs": len(needs),
                "queries_with_unprompted_amount_or_year": sum(
                    research_policy.ungrounded(n.search.query, task)
                    for n in needs.values()
                ),
                "affected_obligations": sum(
                    research_policy.ungrounded(n.model_dump_json(), task)
                    for n in needs.values()
                ),
            }

        before = counts()
        research_policy.scoped(needs, task)
        after = counts()
        if after["affected_obligations"]:
            raise ValueError("Planning assumption entered a lookup")
        output[row["model"]] = {"original": before, "replayed": after}
    return output


def comparisons(path_a, path_b):
    first, second = load(path_a), load(path_b)
    if (
        first["control"] != second["control"]
        or first["overall"]["cases"] != second["overall"]["cases"]
        or first["overall"]["cases"] != 150
    ):
        raise ValueError("Different comparison cohorts")
    return {
        "entry": first["candidate"],
        "candidate": second["candidate"],
        "baseline": first["control"],
        "prior": first["overall"]["revised"],
        "current": second["overall"],
        "groups": second["groups"],
        "checked_margin": second["best_buy_development_check"]["revised"][
            "rounded_percent"
        ],
    }


def main():
    offline()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--aggregate", type=Path)
    ap.add_argument("--private-contract", type=Path)
    ap.add_argument("--grades", type=Path, nargs=2)
    args = ap.parse_args()
    results = {"development": preparation_spend.report()}
    if args.aggregate:
        results["arithmetic"] = grade_check(args.aggregate)
    if args.private_contract:
        results["planner_replay"] = private_check(args.private_contract)
    if args.grades:
        results["filing_selection"] = comparisons(*args.grades)
    print(json_bytes(results).decode(), end="")


if __name__ == "__main__":
    main()
