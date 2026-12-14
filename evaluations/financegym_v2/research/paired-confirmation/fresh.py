"""Reproduce the descriptive measures in fresh.md with Python's standard library."""

import csv
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from io import StringIO
from pathlib import Path
from statistics import mean

FINGERPRINT = "59eca20872a7c04e0b15917ae2d2f19d021a8e3d6599d5b131705092a016ef30"


def read_results():
    data = Path(__file__).with_name("fresh.csv").read_bytes()
    if sha256(data).hexdigest() != FINGERPRINT:
        raise ValueError("Changed development measurements")
    rows = list(csv.DictReader(StringIO(data.decode("utf-8"))))
    keys = [(r["group"], r["event"], r["workflow"]) for r in rows]
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate result")
    for row in rows:
        if row["workflow"] not in ("v1", "adaptive") or row["final"] not in (
            "complete",
            "qualified",
            "failed",
            "withheld",
            "insufficient_evidence",
            "interrupted",
        ):
            raise ValueError("Unrecognised route or decision")
        if (
            int(row["charged_calls"]) < 0
            or not Decimal(row["estimated_usd"]).is_finite()
            or Decimal(row["estimated_usd"]) < 0
        ):
            raise ValueError("Invalid cost")
        answered = row["final"] in {"complete", "qualified"}
        for label in ("a", "b"):
            history, outlook = (
                int(row[f"{metric}_{label}"]) for metric in ("history", "outlook")
            )
            if not (0 <= history <= 16 and 0 <= outlook <= 12):
                raise ValueError("Invalid reading")
            if not answered and (history or outlook or int(row[f"full_pass_{label}"])):
                raise ValueError("Credit for an unavailable report")
        row["delivered"] = answered
        row["strict"] = row["full_pass_a"] == row["full_pass_b"] == "1"
        row["missing"] = "1" in (row["omission_a"], row["omission_b"])
    return rows


def comparison(rows, groups):
    selected = [r for r in rows if int(r["group"]) in groups]
    if len({r["version"] for r in selected}) != 1 or {
        int(r["group"]) for r in selected
    } != set(groups):
        raise ValueError("Use a single tested version and complete groups")
    panels = {}
    for route in ("adaptive", "v1"):
        series = {
            (r["event"], r["cutoff"]): r for r in selected if r["workflow"] == route
        }
        if not series:
            continue
        panels[route] = series
        print(
            "Groups",
            groups,
            route,
            dict(Counter(r["final"] for r in series.values())),
            "full passes",
            sum(r["strict"] for r in series.values()),
            "omissions or unavailable",
            sum(r["missing"] for r in series.values()),
            "estimated USD",
            sum(Decimal(r["estimated_usd"]) for r in series.values()),
        )
    if groups == (1,):
        return
    a, b = panels["adaptive"], panels["v1"]
    if a.keys() != b.keys():
        raise ValueError("Mismatched question or cutoff")
    for measure in ("history", "outlook"):

        def score(row, measure=measure):
            return mean(int(row[measure + "_" + name]) for name in ("a", "b"))

        differences = {key: score(a[key]) - score(b[key]) for key in a}
        changes = list(differences.values())
        reduced = sorted(changes)[:-1]
        baseline_delivered = [
            change for key, change in differences.items() if b[key]["delivered"]
        ]
        readers = [
            mean(
                int(a[k][measure + "_" + who]) - int(b[k][measure + "_" + who])
                for k in a
            )
            for who in ("a", "b")
        ]
        both = [
            d
            for key, d in differences.items()
            if a[key]["delivered"] and b[key]["delivered"]
        ]
        print(
            measure,
            "adaptive",
            round(mean(map(score, a.values())), 3),
            "V1",
            round(mean(map(score, b.values())), 3),
            "change",
            round(mean(changes), 3),
            "win/tie/loss",
            (
                sum(d > 0 for d in changes),
                changes.count(0),
                sum(d < 0 for d in changes),
            ),
            "excluding largest gain",
            round(mean(reduced), 3) if reduced else None,
            "V1 delivered",
            round(mean(baseline_delivered), 3) if baseline_delivered else None,
            "by reader",
            readers,
            "both delivered",
            round(mean(both), 3) if both else None,
        )


# Outcome key for the latest comparison only. The references and definitions
# are in fresh.md. This script lives in the evaluator, outside the writer.
OUTCOMES = {
    "winter": "no",
    "sterling": "no",
    "remodelling": "no",
    "claims": "yes",
    "network": None,
    "guyana": "no",
    "lithography": "yes",
    "infrastructure": "yes",
    "express": "yes",
    "services": "yes",
}


def resolved(rows):
    calls = {}
    for route in ("adaptive", "v1"):
        cases = {
            r["event"]: r for r in rows if r["group"] == "12" and r["workflow"] == route
        }
        if cases.keys() != OUTCOMES.keys():
            raise ValueError("Incomplete outcome panel")
        if any(r["call_a"] != r["call_b"] for r in cases.values()):
            raise ValueError("Readers disagreed on forecast direction")
        panel = {k: cases[k]["call_a"] for k, v in OUTCOMES.items() if v is not None}
        definite = {k for k, v in panel.items() if v in {"yes", "no"}}
        calls[route] = definite
        marks = Counter(
            "correct" if v == OUTCOMES[k] else "wrong" if k in definite else v
            for k, v in panel.items()
        )
        print("Group 12 outcomes", route, len(panel), "resolvable", dict(marks))
    print("Definite calls in common", sorted(calls["adaptive"] & calls["v1"]))


if __name__ == "__main__":
    entries = read_results()
    resolved(entries)
    for group in [(1,), (2,), (3,), (4,), (5,), (6, 7), (8, 9), (10,), (11,), (12,)]:
        comparison(entries, group)
    print(
        len(entries),
        "assignments",
        sum(int(r["charged_calls"]) for r in entries),
        "receipts",
        sum(r["delivered"] for r in entries),
        "reports",
        sum(Decimal(r["estimated_usd"]) for r in entries),
        "estimated USD from receipts",
    )
    print("Reserved separately for one failed review", Decimal("0.042365"), "USD")
