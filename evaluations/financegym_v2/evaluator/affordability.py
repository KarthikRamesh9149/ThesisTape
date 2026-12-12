"""Cost sensitivities from the original confirmed receipts. Never dispatch or infer a quality score."""

import statistics
from collections import defaultdict
from decimal import ROUND_CEILING
from decimal import Decimal as D
from math import ceil

from scripts.run_checkpoint import load
from scripts.sol_baseline import json_bytes
from scripts.sol_provider import MODEL, MODEL_RATES, reservation_cost

from .. import batch, preparation_spend, test_spend
from ..__main__ import offline
from ..evidence import ROOT


def stats(values):
    data = sorted(values)
    return {
        "n": len(data),
        "median": str(statistics.median(data)),
        "p90": str(data[ceil(0.9 * len(data)) - 1]),
        "max": str(data[-1]),
        "mean": str(round(sum(data) / len(data), 9)),
    }


def replay(rows, pool, *, case_cap=D(".25"), floor=D(".15")):
    plan = {
        "maximum_usd": str(pool),
        "unstarted_floor_usd": str(floor),
        "budget_policy": "sequential-pool-v1",
    }
    paid = D(0)
    for i, r in enumerate(rows):
        ticket = batch.allocated_ticket(
            plan, {"maximum_case_usd": str(case_cap)}, len(rows) - i - 1, paid
        )
        if D(r["peak_required_usd"]) > D(ticket["cap_usd"]):
            return i
        paid += D(r["settled_usd"])
    return len(rows)


def report():
    data = load(ROOT / "research/public-web-cost.json")
    team = [r for r in data["attempts"] if r["arm"] == "team"]
    settled, held = batch._prior_exposure()
    rows = [D(r["settled_usd"]) for r in team]
    completed_review = [D(r["settled_usd"]) for r in team if r["recorded_reviews"]]
    expensive = max(team, key=lambda r: D(r["settled_usd"]))
    released = [
        D(r["settled_usd"]) for r in team if r["state"] in {"complete", "qualified"}
    ]
    per_review = sum(completed_review) / len(completed_review)
    stages = defaultdict(list)
    # Published cost file is portable. Original journals are required only for token-level verification.
    if all((test_spend.RUNS / r["assignment"] / "run.json").is_file() for r in team):
        from .public_cost import audit

        if audit() != data:
            raise ValueError("Different source receipts")
        for row in team:
            record = load(test_spend.RUNS / row["assignment"] / "run.json")
            for stage, c in record["calls"].items():
                usage = c["provider"]["usage"]
                stages[stage].append(
                    {
                        "input": usage["input_tokens"],
                        "output_including_reasoning": usage["output_tokens"],
                        "reasoning": usage.get("output_tokens_details", {}).get(
                            "reasoning_tokens", 0
                        ),
                        "cached": usage["input_tokens_details"].get("cached_tokens", 0),
                        "elapsed_ms": c["provider"]["elapsed_ms"],
                        "billed_estimate": D(c["estimated_model_cost_usd"]),
                        "reserved": D(c["reservation_usd"]),
                    }
                )
    initial = per_review * 400
    # A replay scenario, including a full second repair reservation on 100 cases.
    second = reservation_cost(12500, 2000, MODEL) + reservation_cost(12500, 2700, MODEL)
    stress = [
        {
            **r,
            "settled_usd": str(D(r["settled_usd"]) + second),
            "peak_required_usd": str(
                max(D(r["peak_required_usd"]), D(r["settled_usd"]) + second)
            ),
        }
        for r in team
    ]
    plans = {}
    for pool in map(D, ["60", "67.50", "70", "80", "82", "85"]):
        # $2 for an eight-slot test, then a four-event extension up to another $4 and $12 contingency.
        prior_validation = D(6)
        contingency = D(12)
        required = pool + contingency + prior_validation
        plans[str(pool)] = {
            "average_available": str(pool / 400),
            "required_funds_including_reserve_and_hold": str(required + held),
            "minimum_new_project_cap": str(
                (settled + held + required).quantize(D(".01"), rounding=ROUND_CEILING)
            ),
            "slots_funded_repeating_history": replay(team * 40, pool),
            "slots_funded_repeating_max": replay([expensive] * 400, pool),
            "slots_funded_expensive_recovery_every_case": replay(stress * 40, pool),
            "spare_at_reviewed_mean": str(round(pool - initial, 6)),
            "extra_recovery_capacity_at_mean": max(0, int((pool - initial) // second)),
        }
    # Compare headroom without increasing either the $82 pool or any existing authorization.
    sensitivity = {}
    for cap in map(D, [".25", ".30", ".32"]):
        for floor in map(D, [".15", ".18", ".19"]):
            sequence = [
                stress[i % len(team)] if i % 4 == 0 else team[i % len(team)]
                for i in range(400)
            ]
            sensitivity[f"{cap}/{floor}"] = {
                "one_in_four": replay(sequence, D(82), case_cap=cap, floor=floor),
                "every_case": replay(stress * 40, D(82), case_cap=cap, floor=floor),
                "maximum_observed": replay(
                    [expensive] * 400, D(82), case_cap=cap, floor=floor
                ),
            }
    return {
        "cap_floor_stress": sensitivity,
        "warning": "Cost-only stress test. Repeated observed paths ignore the production stop on withholding. No release-rate inference.",
        "prior_estimated_usd": str(settled),
        "held_usd": str(held),
        "preparation": preparation_spend.report(),
        "team_cost": stats(rows),
        "team_peak": stats([D(r["peak_required_usd"]) for r in team]),
        "at_all_attempt_mean_400": str(sum(rows) * 40),
        "at_reviewed_mean_400": str(round(initial, 6)),
        "at_released_mean_400": str(sum(released) * 200),
        "at_maximum_observed_400": str(max(rows) * 400),
        "additional_full_repair_reservation": str(second),
        "at_reviewed_mean_and_100_repairs": str(round(initial + 100 * second, 6)),
        "stage_distribution": {
            k: {s: stats([r[s] for r in a]) for s in a[0]} for k, a in stages.items()
        },
        "plans": plans,
        "rates": MODEL_RATES,
    }


if __name__ == "__main__":
    offline()
    print(json_bytes(report()).decode(), end="")
