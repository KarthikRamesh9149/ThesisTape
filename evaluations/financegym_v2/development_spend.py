"""Reprice sealed non-benchmark tests without granting permission to rerun them."""

import re
from decimal import Decimal as D
from pathlib import Path

from scripts.sol_provider import LUNA, MODEL, reservation_cost, usage_cost

from . import comparison_spend
from .quality_account import pinned, require

BASE = D("146.360122600")
SHARED_LIMIT = D(5)
MAXIMUM = D("151.360122600")
ROOT = Path(__file__).resolve().parent / "research"
# Entries pin the assignments, production version, operations and ordered usage.
STUDIES = {
    "paired-retest": (
        "5b3b422ecd40aa9ab9b26c784bf2f7269c9d4886c4f3db203b4d7fb9d630c678",
        "b93c458fb5918145794296a63ca1a96aec579785c50ec5e3cce6b128b15a05bb",
        "4a34620aa006ddef9c15d687cb6b3ba5b08e079f09136a5a3bc05fcd5aa5ce35",
    ),
    "paired-confirmation": (
        "563da6b486208f3493b0e6fe2d049208fa11cf3fc03b39b79336fb7e7e33513d",
        "d3748e723c2f27044ac54b6e679cdfca4d59d1f783ee5f889b7bb41d8e90c044",
        "a49ab4624161fc673b7b696c29ecdb7507082d00b136a0570d651e1a0b70b412",
    ),
}
STAGES = {
    "orchestrator.plan",
    "orchestrator.correct",
    "orchestrator.additions",
    "research.evidence",
    "research.arithmetic",
    "research.arithmetic_repair",
    "forecast.analyze",
    "lead.memo",
    "lead.revise",
    "review.initial",
    "review.recheck",
}


def _calls(slot, calls, cap, identities):
    """Rebuild peak obligation before each response, including the full output hold."""
    cost = peak = D(0)
    stages = set()
    for call in calls:
        stage = call["stage"]
        base = stage.removesuffix(".format")
        require(base in STAGES and stage not in stages, "Unknown or repeated stage")
        if not stages:
            require(stage == "orchestrator.plan", "Missing first stage")
        if stage != base:
            require(base in stages, "Repair without original")
        stages.add(stage)
        model = (
            LUNA
            if slot.endswith("/adaptive")
            and base.startswith(("orchestrator.", "research."))
            else MODEL
        )
        identity = call["response_sha256"]
        require(
            re.fullmatch("[0-9a-f]{64}", identity) and identity not in identities,
            "Duplicate or invalid response",
        )
        identities.add(identity)
        provider = call["provider"]
        require(
            call["model"] == model and 0 < call["max_output"] <= 4096,
            "Wrong price tier",
        )
        reserved = reservation_cost(call["input"], call["max_output"], model)
        actual = usage_cost(provider, expected_model=model)
        require(
            provider["status"] == "completed"
            and provider["usage"]["input_tokens"] <= call["input"]
            and provider["usage"]["output_tokens"] <= call["max_output"]
            and reserved == D(call["reserved"])
            and D(0) <= actual == D(call["cost"]) <= reserved,
            "Usage or reservation mismatch",
        )
        peak = max(peak, cost + reserved)
        require(peak <= cap, "Attempt would overdraw")
        cost += actual
    return cost, peak


def reconcile(plan, record, operations, opening, identities, events):
    """Check one closed comparison and retain zero credit for missing assignments."""
    cap = D(plan["comparison_cap_usd"])
    require(
        plan["workflow"] == record["workflow"] == operations["engine"]
        and plan["head"] == record["candidate"]
        and record["closed"] is True
        and record["prior_holds_usd"]
        == plan["old_held_usd"]
        == ["0.008229375", "0.001302125"]
        and D(plan["owner_maximum_usd"]) == SHARED_LIMIT
        and D(plan["owner_exposure_ceiling"]) == MAXIMUM
        and D(plan["opening_usd"]) == D(record["opening_usd"]) == opening
        and D(plan["max_exposure_usd"])
        == opening + cap
        <= MAXIMUM
        == BASE + SHARED_LIMIT
        and D(record["comparison_limit"]) == cap
        and len(record["rows"])
        == len(plan["assignments"])
        == operations["assigned"]
        == len(operations["rows"])
        == 4,
        "Unexpected budget, version or assignment count",
    )
    total = held = D(0)
    delivered = generations = 0
    slots = set()
    seen = set()
    interruption = record.get("interruption")
    interrupted = []
    for t, row, metrics in zip(
        plan["assignments"], record["rows"], operations["rows"], strict=True
    ):
        slot = t["case"] + "/" + t["arm"]
        event = (t["question"], t["cutoff"])
        require(
            event not in events
            and (event, t["arm"]) not in seen
            and slot not in slots
            and slot == metrics["slot"] == row["slot"]
            and t["arm"] in ("single", "adaptive")
            and t["source_mode"] == "public-web"
            and D(t["cap_usd"]) * 4 == cap
            and row["state"] == metrics["state"]
            and D(row["held"]) == D(metrics["held_usd"]) == 0,
            "Duplicate or unexpected assignment",
        )
        seen.add((event, t["arm"]))
        slots.add(slot)
        calls = row["calls"]
        cost, peak = _calls(slot, calls, D(t["cap_usd"]), identities)
        require(
            cost == D(row["cost"]) == D(metrics["estimated_usd"])
            and len(calls) == metrics["generations"],
            "Assignment charge mismatch",
        )
        delivered_now = row["state"] in {"complete", "qualified"}
        if row["state"] == "interrupted":
            interrupted.append(slot)
            # The original journal held the whole slot. A later receipt audit
            # accounts for the two paid calls before the source parser failed.
            require(
                interruption
                and interruption["pending_slot"] == slot
                and interruption["permission_to_resume"] is False
                and interruption["final_result"] is False
                and interruption["error"] == "PdfStreamError"
                and interruption["pending_generations"] == 0
                and interruption["unmatched_dispatches"] == 0
                and row["unconfirmed_request_count"] == 0
                and D(row["unconfirmed_request_maximum"]) == 0
                and D(interruption["confirmed_interrupted_cost"]) == cost
                and D(interruption["prior_assignment_reservation"])
                == cost + D(interruption["unused_case_capacity"])
                == D(t["cap_usd"])
                and [call["stage"] for call in calls]
                == ["orchestrator.plan", "research.evidence"],
                "Unreconciled interruption",
            )
        if row["state"] == "unattempted":
            require(
                not calls and not row.get("reviewed_sha256"),
                "Unattempted slot has charges",
            )
        else:
            require(
                row["state"]
                in {"complete", "qualified", "withheld", "failed", "interrupted"}
                and metrics["passed_release"] is delivered_now
                and bool(row.get("reviewed_sha256")) == delivered_now
                and row.get("reviewed_sha256") == metrics["release_digest"]
                and (
                    0 < metrics["published_chars"] <= 12000
                    if delivered_now
                    else metrics["published_chars"] == 0
                )
                and D(metrics["peak_case_usd"]) == peak
                and D(metrics["case_cap_usd"]) == D(t["cap_usd"])
                and sum(map(D, metrics["by_stage_usd"].values())) == cost,
                "Mismatch in release or reservation",
            )
        total += cost
        held += D(row["held"])
        delivered += int(delivered_now)
        generations += len(calls)
    cohort = {event for event, _ in seen}
    require(
        (not interrupted and not interruption)
        or (len(interrupted) == 1 and interruption["trace_count"] == generations),
        "Unexpected interruption history",
    )
    require(len(cohort) == 2, "Expected two paired questions")
    events.update(cohort)
    require(
        total == D(record["settled"]) == D(operations["estimated_usd"])
        and held == D(record["held"]) == D(operations["held_usd"]) == 0
        and delivered == operations["release_count"]
        and generations == operations["confirmed_generations"]
        and D(record["retired"]) == cap - total - held >= 0,
        "Development close mismatch",
    )
    return total


def report():
    """Cumulative development spend including the original two-event comparison once."""
    first = comparison_spend.report()
    original = pinned(comparison_spend.DATA, comparison_spend.SEAL)
    total = D(first["settled_estimate_usd"])
    require(D(first["outstanding_usd"]) == 0, "Unclosed previous test")
    identities = {
        c["response_sha256"] for row in original["rows"] for c in row["calls"]
    }
    events = set()
    for name, (plan_hash, receipt_hash, operations_hash) in STUDIES.items():
        folder = ROOT / name
        plan = pinned(folder / "registration.json", plan_hash)
        record = pinned(folder / "receipts.json", receipt_hash)
        operations = pinned(folder / "operations.json", operations_hash)
        require(record["registration"] == plan_hash, "Changed registration")
        total += reconcile(plan, record, operations, BASE + total, identities, events)
    require(0 <= total <= SHARED_LIMIT, "Development allowance exceeded")
    return {
        "settled_estimate_usd": str(total),
        "outstanding_usd": "0",
        "confirmed_generations": len(identities),
        "remaining_authority_usd": "0",
        "unused_usd": str(SHARED_LIMIT - total),
    }
