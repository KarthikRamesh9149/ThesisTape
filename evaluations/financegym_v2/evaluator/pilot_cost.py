"""Compare the primary pilot's verified dispatches with two flat 400-report budgets."""

from collections import Counter, defaultdict
from decimal import Decimal

from scripts.run_checkpoint import load
from scripts.sol_baseline import json_bytes
from scripts.sol_provider import MILLION, MODEL_RATES

from .. import checkpoint, test_spend
from ..evidence import ROOT

CAPS = (Decimal("0.15"), Decimal("0.1875"))


def commitments(record):
    """Peak required funding for the exact saved request size, including overlapping reservations."""
    spent, held = Decimal(0), {}
    required = {}
    for kind, stage in record["events"]:
        call = record["calls"].get(stage)
        if kind == "reserve":
            held[stage] = Decimal(call["reservation_usd"])
            required[stage] = (
                spent + sum(held.values()) + Decimal(call.get("protected_usd", "0"))
            )
        elif kind == "settle":
            del held[stage]
            spent += Decimal(call["estimated_model_cost_usd"])
        else:
            # The primary workflow has unconditional calls. Discretionary skipped calls
            # could change the request path under a different cap.
            raise ValueError("Unsupported conditional event in the primary pilot")
    if held or spent != Decimal(record["estimated_model_cost_usd"]):
        raise ValueError("Unsettled or inconsistent pilot spend")
    return required


def audit(root=test_spend.RUNS):
    cases = {c["id"]: c for c in load(ROOT / "pilot-cases.json")}
    expected = {(case, arm) for case in cases for arm in ("single", "team")}
    primary = root / "paired"
    folders = sorted(path.parent for path in primary.glob("*/*/run.json"))
    if {(folder.parent.name, folder.name) for folder in folders} != expected:
        raise ValueError("All eight primary pilot assignments are required")
    by_arm = {}
    stage_costs = defaultdict(Counter)
    records, assignments, registration = {}, [], set()
    for folder in folders:
        key, charge = test_spend._charge(folder, root)
        if key in records or charge["state"] not in checkpoint.TERMINAL:
            raise ValueError("Duplicate or unfinished primary pilot assignment")
        records[key] = charge
        record = load(folder / "run.json")
        if test_spend._digest(record) != charge["evidence_sha256"]:
            raise ValueError("Pilot checkpoint changed during audit")
        ticket = record["ticket"]
        case, arm = ticket["case"], ticket["arm"]
        if any(
            ticket[k] != cases[case][k] for k in ("question", "cutoff", "family")
        ) or (ticket.get("source_mode", "registered") != "registered"):
            raise ValueError("Assignment differs from the primary fixed-edition pilot")
        registration.add(ticket["registration"])
        required = commitments(record)
        failures = {
            str(cap): next((s for s, amount in required.items() if amount > cap), None)
            for cap in CAPS
        }
        peak_stage = max(required, key=required.get, default=None)
        assignments.append(
            {
                "case": case,
                "arm": arm,
                "state": charge["state"],
                "calls": charge["calls"],
                "settled_usd": charge["settled"],
                "peak_required_usd": str(
                    required[peak_stage] if peak_stage else Decimal(0)
                ),
                "peak_stage": peak_stage,
                "first_dispatch_exceeding_cap": failures,
                "checkpoint_sha256": charge["evidence_sha256"],
            }
        )
        for stage, call in record["calls"].items():
            usage = call["provider"]["usage"]
            output_cost = (
                Decimal(usage["output_tokens"])
                * Decimal(MODEL_RATES[call["model"]]["output"])
                / MILLION
            )
            amount = Decimal(call["estimated_model_cost_usd"])
            cost = stage_costs[arm, stage]
            cost["calls"] += 1
            cost["input_tokens"] += usage["input_tokens"]
            cost["output_tokens"] += usage["output_tokens"]
            cost["input_usd"] += amount - output_cost
            cost["output_usd"] += output_cost
            cost["total_usd"] += amount
    if len(registration) != 1:
        raise ValueError("Mixed registrations in the primary pilot")
    test_spend._unique(records)
    for arm in ("single", "team"):
        rows = [r for r in assignments if r["arm"] == arm]
        mean = sum(Decimal(r["settled_usd"]) for r in rows) / len(rows)
        by_arm[arm] = {
            "reported_states": dict(Counter(row["state"] for row in rows)),
            "mean_settled_usd": str(mean),
            "mean_times_400_usd": str(mean * 400),
            "at_per_report_cap": {},
        }
        for cap in CAPS:
            fits = [
                r for r in rows if r["first_dispatch_exceeding_cap"][str(cap)] is None
            ]
            by_arm[arm]["at_per_report_cap"][str(cap)] = {
                "recorded_sequences_fit": len(fits),
                "complete_or_qualified_sequences_fit": sum(
                    r["state"] in {"complete", "qualified"} for r in fits
                ),
                "assignments": len(rows),
            }
    return {
        "registration": registration.pop(),
        "basis": "Recorded Standard-rate charges and exact saved request limits on four paired fixed-edition cases. Includes failed and withheld assignments. A smaller funded output limit can alter the response and later requests. Public-web retrieval and fresh generation were not tested.",
        "by_arm": by_arm,
        "assignments": assignments,
        "stages": [
            {
                "arm": arm,
                "stage": stage,
                **{k: str(v) if isinstance(v, Decimal) else v for k, v in data.items()},
            }
            for (arm, stage), data in sorted(stage_costs.items())
        ],
    }


if __name__ == "__main__":
    print(json_bytes(audit()).decode(), end="")
