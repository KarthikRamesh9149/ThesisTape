"""Counterfactual headroom under a fixed envelope. No request construction or dispatch."""

import sys
from decimal import Decimal as D
from math import ceil
from statistics import median

from scripts.sol_baseline import json_bytes
from scripts.sol_provider import MODEL, reservation_cost

from ... import batch
from ...quality_account import require
from .audit import P, read


def simulate(series, amount="78", cap=".32", floor=".18"):
    pool = {
        "maximum_usd": amount,
        "unstarted_floor_usd": floor,
        "budget_policy": "sequential-pool-v1",
    }
    paid = D(0)
    failure = None
    for i, (cost, peak) in enumerate(series):
        ticket = batch.allocated_ticket(
            pool, {"maximum_case_usd": cap}, len(series) - i - 1, paid
        )
        if peak > D(ticket["cap_usd"]):
            failure = {
                "slot": i + 1,
                "settled_prefix": str(paid),
                "protected": ticket["unstarted_reserve_usd"],
                "available": ticket["cap_usd"],
                "required": str(peak),
            }
            break
        paid += cost
    total = sum(cost for cost, _ in series)
    return {
        "slots": failure["slot"] - 1 if failure else len(series),
        "first_refusal": failure,
        "total_if_unbounded": str(total),
        "over_individual_cap": sum(peak > D(cap) for _, peak in series),
    }


def run():
    baseline = read(P / "budget.json")
    repair = reservation_cost(12500, 2000, MODEL) + reservation_cost(12500, 2700, MODEL)
    require(
        D(baseline["additional_full_repair_reservation"]) == repair, "Changed price"
    )
    old = [
        (D(x["settled_usd"]), D(x["peak_required_usd"]))
        for x in read(P.parent / "public-web-cost.json")["attempts"]
        if x["arm"] == "team"
    ]
    require(len(old) == 10, "Unexpected old sample")

    def stress(n):
        return [
            (a + repair, max(peak, a + repair)) if n and i % n == 0 else (a, peak)
            for i, (a, peak) in enumerate(old * 40)
        ]

    all_repairs = simulate(stress(1))
    require(
        all_repairs["slots"] == 86 and simulate(stress(4))["slots"] == 400,
        "Changed historical allocation",
    )
    results = read(P / "development.json")["attempts"]
    receipts = read(P / "quality-receipts.json")["rows"]
    arms = {}
    for arm in ("single", "adaptive", "team"):
        group = [(r, receipts[k]) for k, r in results.items() if k.endswith("/" + arm)]
        review, lag, base = [], [], []
        for row, record in group:
            cost = D(row["cost"]) + D(row["held"])
            base.append((cost, max(cost, D(row["peak"]))))
            if row["elapsed_ms"]:
                lag.append(row["elapsed_ms"])
            review.extend(
                D(c["reservation_usd"])
                for c in record["calls"]
                if c["stage"].startswith("review.")
            )
        rates = {}
        for name, inc, repeat in [
            ("recorded", 0, 0),
            ("context", 1800, 0),
            ("context_recovery_q4", 1800, 4),
            ("context_recovery_all", 1800, 1),
            ("long", 4000, 4),
        ]:
            series = []
            for i in range(400):
                row, record = group[i % len(group)]
                # What if every context-bearing call added this many uncached input tokens?
                grow = sum(
                    reservation_cost(c["count"] + inc, 1, c["model"])
                    - reservation_cost(c["count"], 1, c["model"])
                    for c in record["calls"]
                    if c["stage"] != "orchestrator.plan"
                )
                a, b = base[i % len(group)]
                # A stopped or failed assignment is not a cheap completed one. Model
                # prospective recovery by charging the full slot, never retry its actual receipt.
                if inc and row["state"] in ("blocked", "failed"):
                    series.append((D(".32"), D(".32")))
                else:
                    extra = repair if repeat and i % repeat == 0 else D(0)
                    series.append((a + grow + extra, max(b + grow, a + grow + extra)))
            rates[name] = simulate(series)
        arms[arm] = {
            "n": len(group),
            "revised": sum(g["revised"] for g, _ in group),
            "useful": sum(g["useful"] for g, _ in group),
            "latency_ms_n": len(lag),
            "median_ms": median(lag),
            "p95_ms": sorted(lag)[ceil(0.95 * len(lag)) - 1],
            "peak_review": str(max(review)),
            "reviews_above_058": sum(a > D(".058") for a in review),
            "review_n": len(review),
            "scenarios": rates,
        }
    data = {
        "method": "Historical receipts replayed cyclically with the original sequential ticket policy. No V2.1 provider measurements. Growth is additional tokens per non-planning call priced at cache-write maximum. Q4 means one extra bounded edit and review each fourth assignment. No increases to project limits.",
        "old_team": {
            "all": all_repairs,
            "one_in_four": simulate(stress(4)),
            "base": simulate(stress(0)),
            "repair": str(repair),
            "sensitivity": {
                str(n): simulate(stress(1), amount=str(n)) for n in (74, 76, 78, 82, 85)
            },
        },
        "development": arms,
        "worst_unpooled": str(D("0.32") * 400),
        "prior_authority": "closed",
        "balance_unconfirmed": True,
    }
    return data


if __name__ == "__main__":
    require(getattr(sys, "thesistape_offline", False), "Offline guard required")
    print(json_bytes(run()).decode(), end="")
