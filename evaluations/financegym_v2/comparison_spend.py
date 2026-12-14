"""Verify and price the sealed four-attempt development comparison. No launch capability."""

import re
from decimal import Decimal as D
from pathlib import Path

from scripts.sol_provider import LUNA, MODEL, reservation_cost, usage_cost

from .quality_account import pinned, require

DATA = Path(__file__).resolve().parent / "research/paired-check/receipts.json"
SEAL = "764c8ae7429cc76881cd06292f6fc47afc527899f2081e06a548ac44818c86ed"
REGISTRATION = "8ed370cca4b8dd05cc98cd38c2792c6156b187e9cc6f30f8d6657d51954d0978"
LIMIT = D("1.28")
CAP = D(".32")
ORDER = ("cloud/single", "cloud/adaptive", "monetary/adaptive", "monetary/single")


def reconcile(record):
    """Reprice each completed request in its recorded order without touching older holds."""
    require(
        record["registration"] == REGISTRATION
        and record["closed"] is True
        and D(record["comparison_limit"]) == LIMIT
        and record["workflow"]
        == "c0186388abba6e09655e0b25d126a26c57d44576213852d1380e19bdae094f1a"
        and record["candidate"] == "5a7602cf0aafd6eb19270355365434bc82ba4fc1",
        "Wrong comparison",
    )
    require(
        record["opening_usd"] == "146.360122600"
        and record["prior_holds_usd"] == ["0.008229375", "0.001302125"],
        "Opening changed",
    )
    require(
        [r["slot"] for r in record["rows"]] == list(ORDER),
        "Missing or reordered assignments",
    )
    settled, identities = D(0), set()
    for row in record["rows"]:
        slot = row["slot"]
        adaptive = slot.endswith("/adaptive")
        stages = ["orchestrator.plan", "research.evidence"]
        if slot == "cloud/adaptive":
            stages.append("research.arithmetic")
        if adaptive:
            stages.append("forecast.analyze")
        stages.extend(["lead.memo", "review.initial", "lead.revise", "review.recheck"])
        require(
            [c["stage"] for c in row["calls"]] == stages,
            "Missing, duplicated or reordered stage",
        )
        require(settled + CAP <= LIMIT, "Cannot fund case")
        cost = D(0)
        for call in row["calls"]:
            expected = (
                LUNA
                if adaptive and call["stage"].startswith(("orchestrator.", "research."))
                else MODEL
            )
            require(call["model"] == expected, "Wrong model")
            response = call["response_sha256"]
            require(
                re.fullmatch(r"[0-9a-f]{64}", response) and response not in identities,
                "Duplicate response",
            )
            identities.add(response)
            reserved = reservation_cost(call["input"], call["max_output"], expected)
            price = usage_cost(call["provider"], expected_model=expected)
            require(
                cost + reserved <= CAP
                and call["provider"]["status"] == "completed"
                and call["provider"]["usage"]["input_tokens"] <= call["input"]
                and reserved == D(call["reserved"])
                and price == D(call["cost"]) <= reserved
                and call["provider"]["usage"]["output_tokens"] <= call["max_output"],
                "Cost or reservation mismatch",
            )
            cost += price
        require(
            cost == D(row["cost"]) and cost <= CAP and D(row["held"]) == 0,
            "Case cost mismatch",
        )
        require(
            row["state"] in {"withheld", "complete", "qualified"}
            and bool(row.get("reviewed_sha256")) == (row["state"] != "withheld"),
            "Inconsistent release",
        )
        settled += cost
    require(
        settled == D(record["settled"])
        and D(record["held"]) == 0
        and D(record["retired"]) == LIMIT - settled >= 0,
        "Comparison cap mismatch",
    )
    return {
        "settled_estimate_usd": str(settled),
        "outstanding_usd": "0",
        "confirmed_generations": len(identities),
        "remaining_authority_usd": "0",
    }


def report():
    return reconcile(pinned(DATA, SEAL))
