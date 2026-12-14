"""Verify every assignment in the balanced development panels, without a provider."""

from collections import Counter
from decimal import Decimal as D
from statistics import median

from astra import check, matched, pool_range, read_results, summarise
from validation import audit_counts, diagnostics, direction_check, performance

FINGERPRINT = "2c7d0c509e49b20a6ea7f4b5d414a0e8c04fee7bbd155362bc9f7df650b719bb"
COSTS = {7: D("5.7334742"), 8: D("6.4103277")}
REVISIONS = {7: "747ab929fcf5", 8: "3ff9ea06b485"}


def coverage(items):
    """Count unaddressed items separately from the average score on answered items."""
    values = {"history": [], "outlook": []}
    material = 0
    for row in items:
        for col in ("a", "b"):
            for key, count in (("history", 4), ("outlook", 3)):
                marks = list(map(int, row[f"{key}_marks_{col}"].split()))
                check(
                    len(marks) == count
                    and all(0 <= x <= 4 for x in marks)
                    and sum(marks) == int(row[f"{key}_{col}"]),
                    "Reader marks disagree with the reported result",
                )
                values[key].extend(marks)
            for flag in ("gap", "material"):
                allowed = ("0", "1") if row["released"] == "1" else ("",)
                check(row[f"{flag}_{col}"] in allowed, "Invalid reader flag")
        if row["released"] == "1":
            check(
                max(row["gap_a"], row["gap_b"]) == row["reader_gap"],
                "Changed omission flag",
            )
            material += "1" in (row["material_a"], row["material_b"])
    result = {"reader_material_flags": material}
    for name, marks in values.items():
        answered = sum(m > 0 for m in marks)
        result[name] = {
            "zeros": len(marks) - answered,
            "items": len(marks),
            "mean_when_addressed": round(sum(marks) / answered, 3)
            if answered
            else None,
        }
    return result


def gates(rows):
    """Apply the declared study targets. This cannot approve a paid benchmark."""
    v1 = summarise(rows, "v1")
    v2 = summarise(rows, "adaptive")
    audit = audit_counts(pair["adaptive"] for pair in rows.values())
    return {
        "all_reports_delivered": v2["delivered"] == len(rows),
        "history_at_least_12": v2["history"] >= 12,
        "outlook_at_least_9": v2["outlook"] >= 9,
        "no_material_error_detected": audit.get("audit_error", 0) == 0
        and coverage(p["adaptive"] for p in rows.values())["reader_material_flags"] == 0
        and v2["delivered"] > 0,
        "more_correct_directions": v2["correct"] > v1["correct"],
    }


def delivery(items):
    rows = list(items)
    timings = [int(r["elapsed_ms"]) for r in rows]
    check(all(v > 0 for v in timings), "Invalid task duration")
    check(
        all(r["recovery_attempted"] in ("0", "1") for r in rows),
        "Invalid recovery flag",
    )
    attempts = [r for r in rows if r["recovery_attempted"] == "1"]
    check(
        all(r["initial"] == "withheld" for r in attempts),
        "Recovery without a withheld primary",
    )
    return {
        "median_seconds": round(median(timings) / 1000, 1),
        "recovery_attempts": len(attempts),
        "recovered": sum(int(r["released"]) for r in attempts),
    }


def report(n, rows):
    check(
        all(p["adaptive"]["commit"] == REVISIONS[n] for p in rows.values()),
        "Unexpected generation revision",
    )
    check(
        Counter(p["v1"]["actual"] for p in rows.values()) == {"yes": 6, "no": 6},
        "Unbalanced or unresolved outcomes",
    )
    check(COSTS[n] <= D("13.80"), "Paired study budget exceeded")
    print(f"Panel {n} · {len(rows)} paired events · {REVISIONS[n]}")
    print("Forecast handoff", diagnostics(rows))
    for arm in ("v1", "adaptive"):
        print(
            arm,
            summarise(rows, arm),
            audit_counts(pair[arm] for pair in rows.values()),
            coverage(pair[arm] for pair in rows.values()),
            delivery(pair[arm] for pair in rows.values()),
        )
    performance(rows)
    direction_check(rows)
    print("Study checks", gates(rows))
    print("Illustrative pool for 400 at 18c floor in USD", pool_range(rows))
    shared = {
        k: p for k, p in rows.items() if all(a["released"] == "1" for a in p.values())
    }
    if shared:
        print("Selection check only · both delivered", len(shared))
        for arm in ("v1", "adaptive"):
            print(arm, summarise(shared, arm))
    # Show how much a single event can change the sign of the paired advantage.
    differences = []
    for removed in rows:
        rest = {k: v for k, v in rows.items() if k != removed}
        pairs = matched(rest)
        differences.append(pairs["wins"] - pairs["losses"])
    print("One event omitted, change in hit count", min(differences), max(differences))
    print("Estimated combined USD", COSTS[n])
    return all(gates(rows).values())


def main():
    panels = read_results("delivery.csv", FINGERPRINT, COSTS)
    passed = [report(n, rows) for n, rows in sorted(panels.items())]
    print("Both panels meet the measured targets", all(passed))
    print("This measures local delivery and grading. It cannot authorise a funded run.")


if __name__ == "__main__":
    main()
