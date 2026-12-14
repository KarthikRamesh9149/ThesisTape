"""Audit all first attempts, including withheld reports. No provider access."""

import csv
import json
from collections import Counter
from decimal import Decimal as D
from hashlib import sha256
from io import StringIO
from pathlib import Path

from astra import check, matched, read_results, summarise
from delivery import COSTS, FINGERPRINT, coverage, delivery, gates
from validation import audit_counts, diagnostics, direction_check

FRESH = "4db40a6aa71fee542c1c3324a3580280543237ef3732af4d54b5aad0a462a702"
TOTAL = D("5.8221681")
REVISION = "5cf176a2d8da"
RETEST = "acc968afd002bb855e498c8493b16f8baa4d8a39639143233cc53e08fd2fa48d"


def cost_stress(measurements, ceiling=D(100), floor=D(".20")):
    """Rotate measured charges. A blocked reservation ends that path, with no assumed release."""
    check(0 < len(measurements) <= 400, "Empty or invalid development panel")
    check(
        D(0) < ceiling <= 100 and D(0) <= floor <= ceiling / 400,
        "Invalid budget or minimum reserve",
    )
    check(
        all(D(0) <= spent <= peak <= D(".65") for spent, peak in measurements),
        "Invalid adaptive exposure",
    )
    paths = []
    for offset in range(len(measurements)):
        paid = required = D(0)
        count = 0
        for index in range(400):
            spent, peak = measurements[(offset + index) % len(measurements)]
            required = max(required, paid + peak + floor * (399 - index))
            if required <= ceiling:
                count += 1
            paid += spent
        paths.append((paid, required, count))
    return {
        "ceiling": str(ceiling),
        "floor": str(floor),
        "charge_range": [str(f(group[0] for group in paths)) for f in (min, max)],
        "pool_range": [str(f(group[1] for group in paths)) for f in (min, max)],
        "affordable_rotations": sum(path[2] == 400 for path in paths),
        "path_count": len(paths),
        "smallest_funded_prefix": min(path[2] for path in paths),
    }


def regressions():
    data = Path(__file__).with_name("regressions.csv").read_bytes()
    check(sha256(data).hexdigest() == RETEST, "Changed regressions")
    rows = list(csv.DictReader(StringIO(data.decode())))
    prior = {
        r["event"]
        for r in csv.DictReader(
            Path(__file__).with_name("delivery.csv").read_text().splitlines()
        )
        if r["workflow"] == "adaptive" and r["panel"] == "8" and r["released"] == "0"
    }
    check(len(prior) == 6, "Original failures missing")
    events = set(prior)
    total = D(0)
    for panel, commit, cost in RETEST_PANELS:
        group = [row for row in rows if row["panel"] == str(panel)]
        check(
            {r["event"] for r in group} == events and len(group) == len(events),
            "Retest assignment mismatch",
        )
        check(
            all(
                r["commit"] == commit
                and 0 < D(r["cost_usd"]) <= D(r["peak_usd"]) <= D(".85")
                and int(r["calls"]) > 0
                and r["final"]
                in {
                    "complete",
                    "qualified",
                    "withheld",
                    "failed",
                    "insufficient_evidence",
                }
                and int(r["released"]) == int(r["final"] in {"complete", "qualified"})
                for r in group
            ),
            "Bad retest row",
        )
        check(sum(D(r["cost_usd"]) for r in group) == cost, "Retest charge mismatch")
        events = {r["event"] for r in group if r["released"] == "0"}
        print("Retest", panel, dict(Counter(r["final"] for r in group)), cost)
        total += cost
    check(
        {int(r["panel"]) for r in rows} == {n for n, _, _ in RETEST_PANELS},
        "Unexpected retest",
    )
    print(
        "Original failures with a later release",
        len(prior) - len(events),
        "of",
        len(prior),
        "remaining",
        sorted(events),
        "total USD",
        total,
    )
    return prior


ADAPTIVE_RUNS = {
    11: (
        "527382edb4cbc6ce935297467ade38cd31a18a7ab320a174d2fcc5e590e69a5c",
        "42096e503489",
        D("2.0253728"),
        D("0.85"),
    ),
    15: (
        "c01f3c355eb333706cc4db5323029ed9b53acff292274f357c0aca86f4315170",
        "472b7d36283e",
        D("1.8610141"),
        D("0.65"),
    ),
    16: (
        "aed3de0c591ae5431af22068d78a09c24c25b0868a33f14f11d52d72c72a63ea",
        "c7f7bb67d0bd",
        D("0.9917107"),
        D("0.85"),
    ),
}


def check_single(panel, digest, revision, cost, cap, expected=None):
    """Check adaptive-only runs separately, including failures with zero grades."""
    raw = Path(__file__).with_name(f"adaptive-{panel}.csv").read_bytes()
    check(sha256(raw).hexdigest() == digest, "Changed adaptive results")
    items = list(csv.DictReader(StringIO(raw.decode())))
    events = {}
    for row in items:
        key = row["event"]
        check(
            key not in events
            and int(row["panel"]) == panel
            and row["workflow"] == "adaptive"
            and row["commit"] == revision,
            "Duplicate or mismatched assignment",
        )
        released = row["final"] in {"complete", "qualified"}
        check(
            row["final"]
            in {"complete", "qualified", "withheld", "insufficient_evidence", "failed"}
            and int(row["released"]) == int(released),
            "Inconsistent disposition",
        )
        check(
            0 < D(row["cost_usd"]) <= D(row["peak_usd"]) <= cap
            and int(row["calls"]) > 0,
            "Invalid cost or exposure",
        )
        for field, maximum in (("history", 16), ("outlook", 12)):
            values = [int(row[f"{field}_{col}"]) for col in ("a", "b")]
            check(
                all(0 <= v <= maximum and (released or v == 0) for v in values),
                "Invalid score",
            )
            row[field] = sum(values) / 2
        a, b = row["call_a"], row["call_b"]
        allowed = {"yes", "no", "unclear"} if released else {"unavailable"}
        check(
            a in allowed
            and b in allowed
            and row["ranked"] == (a if a == b else "disagree"),
            "Invalid prediction",
        )
        check(
            row["actual"] in {"yes", "no"}
            and int(row["correct"]) == int(released and row["actual"] == row["ranked"])
            and row["sources"].startswith("https://"),
            "Unverified outcome",
        )
        if expected is not None:
            check(
                key in expected
                and all(
                    row[k] == expected[key][k]
                    for k in ("question", "cutoff", "event_definition", "actual")
                ),
                "Changed retest case",
            )
        events[key] = {"adaptive": row}
    if expected is not None:
        check(set(events) == set(expected), "Incomplete retest")
    check(
        sum(D(r["cost_usd"]) for r in items) == cost,
        "Participant costs differ from the ledger",
    )
    print(
        "Adaptive-only",
        panel,
        summarise(events, "adaptive"),
        coverage(items),
        audit_counts(items),
        delivery(items),
    )
    return {key: r["adaptive"] for key, r in events.items()}


def confirm_adaptive(rows):
    # Never replace an original grade with a later, selected attempt.
    sample = {
        k: p["adaptive"]
        for k, p in rows.items()
        if p["adaptive"]["final"] == "withheld"
    }
    check(len(sample) == 6, "Unexpected panel 13 failures")
    original = {
        r["event"]: r
        for r in csv.DictReader(
            Path(__file__).with_name("delivery.csv").read_text().splitlines()
        )
        if r["panel"] == "8" and r["workflow"] == "adaptive" and r["released"] == "0"
    }
    retests = list(
        csv.DictReader(
            Path(__file__).with_name("regressions.csv").read_text().splitlines()
        )
    )
    for panel, args in ADAPTIVE_RUNS.items():
        if panel == 15:
            expected = sample
        else:
            expected = {
                r["event"]: original[r["event"]]
                for r in retests
                if int(r["panel"]) == panel
            }
        group = check_single(panel, *args, expected=expected)
        if panel in {11, 16, 17, 19}:
            for r in retests:
                if int(r["panel"]) == panel:
                    check(
                        all(group[r["event"]][k] == value for k, value in r.items()),
                        "Inconsistent regression summary",
                    )


def check_unreleased(previous):
    """A closed cohort without releases has no reader sheets. Keep every zero."""
    data = Path(__file__).with_name("unreleased.csv").read_bytes()
    check(
        sha256(data).hexdigest()
        == "8c60c249a3eb71389206b7a00f166a003fad879f3a9fa941b46b985fc4082ba2",
        "Changed failure ledger",
    )
    rows = list(csv.DictReader(StringIO(data.decode())))
    keys = {r["event"] for r in rows}
    check(
        len(keys) == len(rows) == 4 and keys.isdisjoint(previous),
        "Unexpected transfer set",
    )
    check(
        len({r["question"] for r in rows}) == 4
        and Counter(r["actual"] for r in rows) == {"yes": 2, "no": 2},
        "Changed questions or outcomes",
    )
    for r in rows:
        check(
            r["panel"] == "18"
            and r["commit"] == "f785018c5c17"
            and r["initial"] == "withheld"
            and r["final"] == "failed"
            and r["ranked"] == "unavailable",
            "Invalid attempt",
        )
        check(
            all(r[k] == "0" for k in ("released", "correct", "history", "outlook")),
            "Credit for missing evidence",
        )
        check(
            r["recovery_detail"]
            == "Insufficient funding for recovery writer and protected review"
            and int(r["calls"]) > 0,
            "Missing charge or stop",
        )
    measurements = [(D(r["cost_usd"]), D(r["peak_usd"])) for r in rows]
    check(
        all(D(0) < cost <= peak <= D(".46") for cost, peak in measurements)
        and sum(c for c, _ in measurements) == TRANSFER_COST,
        "Changed held-out cost",
    )
    print("Final four, repeated cost pattern only", cost_stress(measurements))
    print(
        "Fresh adaptive delivery 0/4. No released text to grade. Estimated USD",
        TRANSFER_COST,
    )


TRANSFER_COST = D("1.2689786")


def main():
    read_results("delivery.csv", FINGERPRINT, COSTS)
    prior = regressions()
    rows = read_results("prospective.csv", FRESH, {13: TOTAL})[13]
    confirm_adaptive(rows)
    check_unreleased(set(rows) | prior)
    check(TOTAL <= D("11.40"), "Panel exceeded funding")
    check(prior.isdisjoint(rows), "Retest counted as fresh")
    check(
        Counter(p["v1"]["actual"] for p in rows.values()) == {"yes": 6, "no": 6},
        "Unresolved or unbalanced outcomes",
    )
    check(
        {pair["adaptive"]["commit"] for pair in rows.values()} == {REVISION},
        "Unexpected revision",
    )
    check(
        all(D(p["adaptive"]["peak_usd"]) <= D(".65") for p in rows.values()),
        "Adaptive limit exceeded",
    )
    print("Fresh event pairs", len(rows), "total estimated USD", TOTAL)
    for arm in ("v1", "adaptive"):
        group = [pair[arm] for pair in rows.values()]
        print(
            arm,
            summarise(rows, arm),
            coverage(group),
            audit_counts(group),
            delivery(group),
        )
    print("Estimated plus reserved USD", TOTAL + D(".059985"))
    print("Forecast handoffs", diagnostics(rows))
    print("Paired differences", matched(rows))
    direction_check(rows)
    print("Development thresholds", gates(rows))
    measurements = [
        (D(x["adaptive"]["cost_usd"]), D(x["adaptive"]["peak_usd"]))
        for x in rows.values()
    ]
    for ceiling in (D("87.80"), D(100)):
        print(json.dumps(cost_stress(measurements, ceiling), sort_keys=True))
    # Retest assignments already appear in the regression ledger.
    charges = (
        sum(c for _, _, c in RETEST_PANELS)
        + TOTAL
        + ADAPTIVE_RUNS[15][2]
        + TRANSFER_COST
    )
    print("All new estimates, counted once", charges, "new hold", D(".059985"))
    print("No paid benchmark or leaderboard score is generated by this check.")


RETEST_PANELS = [
    (11, "42096e503489", D("2.0253728")),
    (12, "ac7c01ade4c6", D("0.9914508")),
    (14, "2cfe42c119e9", D("1.1057256")),
    (16, "c7f7bb67d0bd", D("0.9917107")),
    (17, "a58871a5f020", D("0.3702148")),
    (19, "5e66e36a5f63", D("0.3687990")),
]


if __name__ == "__main__":
    main()
