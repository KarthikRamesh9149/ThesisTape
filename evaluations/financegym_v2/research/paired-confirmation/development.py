"""Reproduce each dated comparison offline. No API calls, secret keys or raw reports."""

import json
from collections import Counter
from decimal import Decimal as D
from statistics import mean

from astra import check, matched, read_results, summarise
from confirmation import cost_stress
from delivery import coverage, delivery, gates
from validation import audit_counts, diagnostics

# Each row binds the frozen revision, sample size, combined receipt sum, per-case
# V2 cap and numbers of date checks and metered calls during private replay.
PANELS = {
    20: ("ca48b5a96ab9", 8, "3.9957178", "0.65", 380, 93),
    21: ("3920697356eb", 8, "3.7538341", "0.65", 396, 112),
    22: ("243c11f0b38d", 8, "3.7921377", "0.65", 350, 108),
    23: ("d75523df8596", 8, "4.5009024", "0.65", 376, 116),
    24: ("b8bd352536c1", 4, "1.6729652", "0.46", 170, 50),
    25: ("47ffa6e3fbdb", 4, "1.7792979", "0.46", 185, 52),
    26: ("0cd3339ebf14", 2, "0.9526292", "0.42", 85, 28),
}
FINGERPRINT = "44ea3c041b44386e16b6615295539ce409f0a560df33db33bff28dbe88a2ef37"
LIMIT = D("20.95")
FUTURE = D(100)
ARMS = ("v1", "adaptive")
STAGES = ("research", "forecast", "lead", "review", "recovery")


def read_panels():
    costs = {k: D(v[2]) for k, v in PANELS.items()}
    check(sum(costs.values()) <= LIMIT, "Development limit exceeded")
    return read_results(
        "development.csv", FINGERPRINT, costs, {k: v[1] for k, v in PANELS.items()}
    )


def evaluate(n, pairs):
    revision, count, _, cap, expected_passages, expected_calls = PANELS[n]
    check(len(pairs) == count, "Missing assignment")
    check(
        Counter(pair["adaptive"]["actual"] for pair in pairs.values())
        == {"yes": count // 2, "no": count // 2},
        "Unbalanced or unresolved event selection",
    )
    arms = {}
    for arm in ARMS:
        rows = [pair[arm] for pair in pairs.values()]
        for row in rows:
            charges = {stage: D(row[stage + "_usd"]) for stage in STAGES}
            check(
                min(charges.values()) >= 0
                and sum(charges.values()) == D(row["cost_usd"]),
                "Inconsistent stage charges",
            )
            check(
                bool(int(row["recovery_attempted"])) or charges["recovery"] == 0,
                "Recovery charge without a recovery attempt",
            )
            check(row["commit"] == revision, "Unknown candidate")
            check(
                D(row["peak_usd"])
                <= D(row["committed_peak_usd"])
                <= (D(".30") if arm == "v1" else D(cap)),
                "Attempt over cap",
            )
            check(
                bool(row["event_definition"].strip())
                and bool(row["resolution"].strip()),
                "Missing event definition",
            )
            if row["first_review_peak_usd"]:
                check(
                    arm == "adaptive"
                    and 0
                    < D(row["first_review_peak_usd"])
                    <= D(row["committed_peak_usd"]),
                    "Invalid review reserve",
                )
        arms[arm] = {
            "stage_usd": {
                k: str(sum(D(row[k + "_usd"]) for row in rows)) for k in STAGES
            },
            "undelivered_usd": str(
                sum(D(row["cost_usd"]) for row in rows if row["released"] == "0")
            ),
            **summarise(pairs, arm),
            **delivery(rows),
            **audit_counts(rows),
            "coverage": coverage(rows),
        }
    check(
        sum(row["calls"] for row in arms.values()) == expected_calls,
        "Unbalanced receipt count",
    )
    costs = [
        (D(pair["adaptive"]["cost_usd"]), D(pair["adaptive"]["committed_peak_usd"]))
        for pair in pairs.values()
    ]
    stress = cost_stress(costs, ceiling=FUTURE)
    targets = gates(pairs)
    targets["no_major_omissions"] = not (
        arms["adaptive"]["omissions_in_releases"]
        or arms["adaptive"].get("audit_gap", 0)
    )
    targets["within_all_cost_rotations"] = stress["affordable_rotations"] == count
    return {
        "revision": revision,
        "pairs": count,
        **arms,
        "passage_dates_checked_in_private_replay": expected_passages,
        "forecast_handoff": diagnostics(pairs),
        "paired_correctness": matched(pairs),
        "targets": targets,
        "cost_sensitivity": stress,
    }


def delivery_breakdown(panels):
    """Account for all outcomes, including occasions when neither arm released."""
    events = [pair for panel in panels for pair in panel.values()]
    shared = [p for p in events if all(int(p[k]["released"]) for k in ARMS)]
    result = {"events": len(events), "both_delivered": len(shared)}
    # Diagnostics from the last internal review of the initial attempt.
    # These are model labels and can overlap. They are not blind grades.
    omitted = [
        p["adaptive"]
        for p in events
        if p["adaptive"]["released"] == "0" and p["adaptive"]["primary_direct"] != ""
    ]
    result["unreleased_primary_reviews"] = {
        "available": len(omitted),
        "any_direct": sum(int(r["primary_direct"]) > 0 for r in omitted),
        "any_omission": sum(
            bool(int(r["primary_missed_parts"]) or int(r["primary_missing"]))
            for r in omitted
        ),
        "unsupported_or_wrong": sum(
            bool(int(r["primary_unsupported"]) or int(r["primary_wrong"]))
            for r in omitted
        ),
    }
    for k in ARMS:
        correct = sum(int(p[k]["correct"]) for p in events)
        agreed = sum(int(p[k]["correct"]) for p in shared)
        result[k] = {
            "released": sum(int(p[k]["released"]) for p in events),
            "correct": correct,
            "correct_when_both_delivered": agreed,
            "correct_when_other_missing": correct - agreed,
            "shared_history": mean(p[k]["history"] for p in shared) if shared else None,
            "shared_outlook": mean(p[k]["outlook"] for p in shared) if shared else None,
            "mean_spend_usd": str(
                sum(D(p[k]["cost_usd"]) for p in events) / len(events)
            ),
        }
    return result


def summary(comparisons):
    """Separate receipts and attempt counts from candidate quality."""
    spent = sum(D(v[2]) for v in PANELS.values())
    return {
        "panels": comparisons,
        "fresh_events": sum(v[1] for v in PANELS.values()),
        "estimated_development_usd": str(spent),
        "unspent_development_usd": str(LIMIT - spent),
        "official_v2_score": None,
    }


def main():
    panels = read_panels()
    result = summary({n: evaluate(n, pairs) for n, pairs in panels.items()})
    result["delivery_breakdown"] = {
        "planned": delivery_breakdown([v for k, v in panels.items() if k <= 25]),
        "same_workflow_rounds_24_25": delivery_breakdown([panels[k] for k in (24, 25)]),
    }
    if 26 in panels:
        result["delivery_breakdown"]["supplementary"] = delivery_breakdown([panels[26]])
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
