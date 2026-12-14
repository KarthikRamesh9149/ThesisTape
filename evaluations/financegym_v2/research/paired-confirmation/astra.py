"""Verify the public measurements and print paired development results using only Python."""

import csv
import math
from collections import Counter, defaultdict
from decimal import Decimal as D
from hashlib import sha256
from io import StringIO
from pathlib import Path
from statistics import mean
from urllib.parse import urlsplit

FINGERPRINT = "7a1efcbd3eb938e05d2002b5501791f18b0924b3e3f92e6cb9a462e41b0ff215"
COSTS = {1: D("4.7012318"), 2: D("5.5214544"), 3: D("5.4628252"), 4: D("5.0367914")}
OUTCOMES = ("yes", "no")
STATES = (
    "complete",
    "qualified",
    "failed",
    "withheld",
    "interrupted",
    "insufficient_evidence",
)


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read_results(
    filename="astra.csv", fingerprint=FINGERPRINT, costs=COSTS, sizes=None
):
    data = Path(__file__).with_name(filename).read_bytes()
    check(sha256(data).hexdigest() == fingerprint, "Measurements changed")
    panels = defaultdict(lambda: defaultdict(dict))
    for row in csv.DictReader(StringIO(data.decode("utf-8"))):
        event, arm = row["event"], row["workflow"]
        expected = panels[int(row["panel"])][event]
        check(
            arm in ("v1", "adaptive") and arm not in expected,
            "Unpaired or duplicate measurement",
        )
        check(
            row["final"] in STATES and row["initial"] in STATES, "Unknown disposition"
        )
        released = row["final"] in ("complete", "qualified")
        check(int(row["released"]) == int(released), "Inconsistent release flag")
        upper = D(".30" if arm == "v1" else ".85")
        check(
            D(0) <= D(row["cost_usd"]) <= D(row["peak_usd"]) <= upper, "Unfunded charge"
        )
        check(
            int(row["calls"]) > 0
            and all(
                urlsplit(s).scheme == "https" and urlsplit(s).hostname
                for s in row["sources"].split()
            )
            and row["sources"],
            "Missing provider calls or sources",
        )
        for field, high in (("history", 16), ("outlook", 12)):
            marks = [int(row[f"{field}_{s}"]) for s in ("a", "b")]
            check(
                all(0 <= v <= high and (released or v == 0) for v in marks),
                "Invalid reader score",
            )
            row[field] = mean(marks)
        calls = (row["call_a"], row["call_b"])
        check(
            all(
                c in ((*OUTCOMES, "unclear") if released else ("unavailable",))
                for c in calls
            ),
            "Missing or invalid reader call",
        )
        check(
            row["ranked"] == (calls[0] if calls[0] == calls[1] else "disagree"),
            "Reader disagreement must stay explicit",
        )
        check(row["actual"] in (*OUTCOMES, "unresolved"), "Bad outcome")
        hit = row["actual"] in OUTCOMES and row["ranked"] == row["actual"]
        check(int(row["correct"]) == int(hit), "Incorrect forecast classification")
        if row["final"] == "interrupted":
            check(
                arm == "adaptive"
                and (
                    (
                        int(row["panel"]) == 4
                        and event == "payments"
                        and D(row["cost_usd"]) + D(".0584775") <= D(row["peak_usd"])
                    )
                    or (
                        int(row["panel"]) == 13
                        and event == "domestic-demand"
                        and D(row["cost_usd"]) + D(".059985") <= D(row["peak_usd"])
                    )
                ),
                "Invalid retained request",
            )
        if row["research_tokens"]:
            cap = int(row["research_cap"])
            check(0 <= int(row["research_tokens"]) <= cap, "Research ceiling exceeded")
            if arm == "adaptive":
                check(
                    cap == (1400 if int(row["panel"]) == 1 else 2800),
                    "Unexpected adaptive research limit",
                )
        for flag in ("reader_gap", "both_strict"):
            check(0 <= int(row[flag]) <= int(released), "Invalid diagnostic flag")
        if row["both_strict"] == "1":
            check(
                row["reader_gap"] == "0"
                and all(
                    int(row[f"history_{k}"]) >= 12 and int(row[f"outlook_{k}"]) >= 9
                    for k in ("a", "b")
                ),
                "Inconsistent strict grade",
            )
        check(
            0 <= int(row["repair_tokens"]) <= int(row["repair_cap"]) <= 4096,
            "Repair ceiling exceeded",
        )
        expected[arm] = row
    check(panels.keys() == costs.keys(), "Missing or unexpected development panel")
    seen = set()
    for panel, events in panels.items():
        count = sizes[panel] if sizes else 12
        check(len(events) == count, f"Every panel must include all {count} events")
        commits = set()
        for pair in events.values():
            check(set(pair) == {"v1", "adaptive"}, "Incomplete pair")
            v1, v2 = pair["v1"], pair["adaptive"]
            check(
                all(
                    v1[k] == v2[k]
                    for k in (
                        "question",
                        "cutoff",
                        "commit",
                        "event_definition",
                        "actual",
                        "resolution",
                        "sources",
                    )
                ),
                "Pair mismatch",
            )
            check(v1["question"] not in seen, "Repeated event")
            seen.add(v1["question"])
            commits.add(v1["commit"])
        check(len(commits) == 1, "Different candidates within a panel")
        check(
            sum(D(a["cost_usd"]) for pair in events.values() for a in pair.values())
            == costs[panel],
            "Unbalanced panel",
        )
    return panels


def summarise(events, arm):
    rows = [pair[arm] for pair in events.values()]
    known = [r for r in rows if r["actual"] in OUTCOMES]
    expense = sum(D(r["cost_usd"]) for r in rows)
    return {
        "delivered": sum(int(r["released"]) for r in rows),
        "states": dict(Counter(r["final"] for r in rows)),
        "history": round(mean(r["history"] for r in rows), 3),
        "outlook": round(mean(r["outlook"] for r in rows), 3),
        "correct": sum(int(r["correct"]) for r in known),
        "resolved": len(known),
        "ranked": sum(r["ranked"] in OUTCOMES for r in known),
        "omissions_in_releases": sum(int(r["reader_gap"]) for r in rows),
        "passed_both": sum(int(r["both_strict"]) for r in rows),
        "truncated": sum(bool(r["cut_off_stage"]) for r in rows),
        "calls": sum(int(r["calls"]) for r in rows),
        "estimated_usd": str(expense),
        "peak_usd": str(max(D(r["peak_usd"]) for r in rows)),
        "same_mix_400_usd": str((expense * 400 / len(rows)).quantize(D(".01"))),
        "routes": dict(Counter(r["allocation"] for r in rows)),
    }


def matched(events):
    # Exact paired binary comparison on discordant events. Descriptive only.
    delta = [
        int(pair["adaptive"]["correct"]) - int(pair["v1"]["correct"])
        for pair in events.values()
        if pair["v1"]["actual"] in OUTCOMES
    ]
    wins, losses = delta.count(1), delta.count(-1)
    n = wins + losses
    mass = sum(math.comb(n, i) for i in range(min(wins, losses) + 1)) / (2**n)
    return {
        "wins": wins,
        "losses": losses,
        "ties": len(delta) - n,
        "two_sided_exact_p": round(min(1, 2 * mass), 5),
    }


def pool_range(events):
    """Stress repeated costs, without assuming that a refused case would be released."""
    charges = [
        (D(pair["adaptive"]["cost_usd"]), D(pair["adaptive"]["peak_usd"]))
        for pair in events.values()
    ]

    def budget(start):
        paid = D(0)
        limit = 400 * D(".18")
        for j in range(400):
            amount, high = charges[(j + start) % len(charges)]
            limit = max(limit, paid + high + D(".18") * (399 - j))
            paid += amount
        return max(paid, limit)

    pools = [budget(j) for j in range(len(charges))]
    return [str(v.quantize(D(".01"))) for v in (min(pools), max(pools))]


def main():
    panels = read_results()
    all_pairs = {}
    for panel, events in sorted(panels.items()):
        all_pairs.update({(panel, event): pair for event, pair in events.items()})
        print(f"Panel {panel} · {len(events)} events")
        for arm in ("v1", "adaptive"):
            print(arm, summarise(events, arm))
        print("Paired forecast accuracy", matched(events))
        print("Replayed 400-case pool range at 18c floor in USD", pool_range(events))
    print("All panels · usage estimates in USD", sum(COSTS.values()))
    print("All events across revisions", matched(all_pairs))
    for arm in ("v1", "adaptive"):
        print(arm, summarise(all_pairs, arm))
    delivered = {
        k: pair
        for k, pair in all_pairs.items()
        if all(row["released"] == "1" for row in pair.values())
    }
    print("Selection check only · both delivered", len(delivered), matched(delivered))
    for arm in ("v1", "adaptive"):
        print(arm, summarise(delivered, arm))
    print("One additional reservation in USD", D(".0584775"))


if __name__ == "__main__":
    main()
