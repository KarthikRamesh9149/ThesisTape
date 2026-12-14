"""Check both new comparisons and replay the measurements without provider access."""

from collections import Counter
from decimal import Decimal as D
from statistics import mean

from astra import check, matched, pool_range, read_results, summarise

FINGERPRINT = "60863ff94bc63928286d411745ebf76a6f344fccb60a0b17d0a91d6a75ef0344"
COSTS = {5: D("7.4025436"), 6: D("5.2352021")}
REVISIONS = {5: "affa20c8e1cc", 6: "48c89556b61d"}


def diagnostics(rows):
    expected = {"pairs", "rejected_id", "one_side", "other"}
    sums = Counter()
    for pair in rows.values():
        here = pair["adaptive"]
        stats = {k: int(here[k]) for k in sorted(expected)}
        check(
            min(stats.values()) >= 0
            and sum(stats.values()) == int(here["proposed"]) <= 2,
            "Inconsistent forecast handoff",
        )
        check(
            all(pair["v1"][k] == "" for k in expected | {"proposed"}),
            "Control has no specialist",
        )
        sums.update(stats)
        sums["forwarded_cases"] += bool(stats["pairs"])
    return dict(sorted(sums.items()))


def audit_counts(items):
    totals = Counter()
    for row in items:
        released = row["released"] == "1"
        for key in ("audit_gap", "audit_error", "dates_checked", "quotes_checked"):
            if not released:
                check(row[key] == "", "Audit attached to absent release")
                continue
            val = int(row[key])
            check(
                val in (0, 1) if key.startswith("audit_") else val > 0,
                "Invalid audit count",
            )
            totals[key] += val
    return dict(totals)


def direction_check(rows):
    """Count missing calls as misses and show sensitivity to an imbalanced event mix."""
    sample = [pair for pair in rows.values() if pair["v1"]["actual"] != "unresolved"]
    size = Counter(pair["v1"]["actual"] for pair in sample)
    print("Constant predictions over resolved events", dict(size))
    for arm in ("v1", "adaptive"):
        hits = Counter(
            pair[arm]["actual"] for pair in sample if pair[arm]["correct"] == "1"
        )
        balanced = (
            mean(hits[k] / size[k] for k in ("yes", "no")) if len(size) == 2 else None
        )
        print(
            arm,
            "hits by outcome",
            dict(hits),
            "balanced accuracy",
            None if balanced is None else round(balanced, 4),
        )


def performance(rows):
    for key in ["history", "outlook"]:
        changes = [pair["adaptive"][key] - pair["v1"][key] for pair in rows.values()]
        print(
            key,
            "mean difference",
            round(mean(changes), 3),
            "wins/ties/losses",
            sum(d > 0 for d in changes),
            changes.count(0),
            sum(d < 0 for d in changes),
        )
    print("Forecast accuracy", matched(rows))


def main():
    panels = read_results("validation.csv", FINGERPRINT, COSTS, sizes={5: 16, 6: 12})
    for panel, rows in sorted(panels.items()):
        check(
            all(p["adaptive"]["commit"] == REVISIONS[panel] for p in rows.values()),
            "Changed revision",
        )
        print(f"Panel {panel} · {len(rows)} paired events · {REVISIONS[panel]}")
        print("Forecast handoff", diagnostics(rows))
        for arm in ("v1", "adaptive"):
            print(
                arm,
                summarise(rows, arm),
                audit_counts(pair[arm] for pair in rows.values()),
            )
        performance(rows)
        direction_check(rows)
        if panel == 5:
            # Two readings of the comparison in the same question. Neither earned
            # credit under the predeclared threshold, even before this check.
            reduced = {key: p for key, p in rows.items() if key != "offprice"}
            check(
                len(reduced) == 15
                and all(row["correct"] == "0" for row in rows["offprice"].values()),
                "Comparator check",
            )
            print(
                "Sensitivity · omit ambiguous comparator",
                len(reduced),
                matched(reduced),
            )
            for arm in ("v1", "adaptive"):
                print(arm, "correct", summarise(reduced, arm)["correct"])
        print("Illustrative pool for 400 at 18c floor in USD", pool_range(rows))
        delivered = {
            k: p
            for k, p in rows.items()
            if all(r["released"] == "1" for r in p.values())
        }
        print("Selection check only · both delivered", len(delivered))
        if delivered:
            for arm in ("v1", "adaptive"):
                print(arm, summarise(delivered, arm))
            performance(delivered)
    print("Estimated combined USD", sum(COSTS.values()))


if __name__ == "__main__":
    main()
