"""Offline attestation for a closed, bounded set of development calls.

No provider SDK, execution mode, new budget or permission to re-open completed work.
The development assignment and its limits are distinct from any later experiment.
"""

import json
from decimal import Decimal as D

from scripts.disney_hulu_case import read_saved_file
from scripts.sol_provider import reservation_cost, usage_cost

from .evidence import digest

AUTH = "cbb80d96f398c071bdb51c424c50d8f5f85577228b67e23e756194f9bbbbe276"
CLOSED = "9553bd00bf481a82f1f3bcb49ca3a8a8ac66e6d384f1d9cad00850796b131ff1"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def pinned(file, fingerprint):
    raw = read_saved_file(file)
    require(digest(raw) == fingerprint, "Changed development record")
    return json.loads(raw)


def charges(calls, cap, seen, models):
    """Reprice in actual call order including a full output hold before every settlement."""
    total = peak = D(0)
    stages = set()
    for c in calls:
        model, stage, identity = c["model"], c["stage"], c["response_sha256"]
        require(
            model in models and stage not in stages and identity not in seen,
            "Unknown model, duplicate stage or duplicate response",
        )
        quoted = reservation_cost(c["count"], c["max_output_tokens"], model)
        billed = usage_cost(c["provider"], expected_model=model)
        require(
            quoted == D(c["reservation_usd"])
            and D(0) <= billed == D(c["estimated_model_cost_usd"]) <= quoted,
            "Rate or reserve mismatch",
        )
        require(
            c["provider"]["status"] == "completed"
            and c["provider"]["usage"]["output_tokens"] <= c["max_output_tokens"],
            "Unexpected provider finish",
        )
        peak = max(peak, total + quoted)
        require(peak <= cap, "Case hold would overdraw")
        stages.add(stage)
        seen.add(identity)
        total += billed
    return total, peak


def blocked(row, models, available):
    """Account at full reserved price for an incomplete dispatch. Never infer usage from an error."""
    call = row.get("unresolved")
    if not call:
        require(
            row["state"] in {"failed", "complete", "qualified", "withheld"}
            and row["result_hash"],
            "Unknown development outcome",
        )
        return D(0)
    require(
        row["state"] == "blocked"
        and row["result_hash"] is None
        and row["elapsed_ms"] is None
        and call["stage"] not in {c["stage"] for c in row["calls"]}
        and call["model"] in models
        and len(call["request_sha256"]) == 64
        and len(call["operator_log_sha256"]) == 64
        and not any(
            k in call
            for k in ("provider", "response_sha256", "estimated_model_cost_usd")
        ),
        "Ambiguous receipt state",
    )
    hold = reservation_cost(
        call["input_tokens_preflight"], call["max_output_tokens"], call["model"]
    )
    require(
        D(0) < hold == D(call["reservation_usd"]) <= available,
        "Incorrect dispatch hold",
    )
    return hold


def report(base, initial):
    a = pinned(base / "quality-authority.json", AUTH)
    ledger = pinned(base / "quality-receipts.json", CLOSED)
    require(
        ledger["closed"] is True
        and not ledger["pending"]
        and ledger["authorization"] == AUTH,
        "Unresolved preparation hold",
    )
    settled = D(initial["settled_estimate_usd"])
    limit = D(a["limit"])
    opening = D(a["opening_legacy_estimate"]) + D(a["opening_legacy_hold"])
    require(
        settled == D(a["already_charged"])
        and not D(initial["outstanding_usd"])
        and D(a["remaining_after_contract"]) + settled
        == limit
        == D(5)
        == D(a["funded_study_limit_usd"])
        and opening + limit == D(a["restricted_project_ceiling"]),
        "Approval mismatch",
    )
    seen = {
        r["response_hash"]
        for r in json.loads(read_saved_file(base / "development-receipts.json"))[
            "calls"
        ]
    }
    expected = {}
    for name, sha in ledger["registrations"].items():
        reg = pinned(base / (name + ".json"), sha)
        require(
            reg["version"] == name and D(0) < D(reg["per_case"]) <= D(".40"),
            "Registration drift",
        )
        for group in reg["cases"]:
            for arm in group["arms"]:
                key = "/".join([name, arm, group["id"], arm])
                require(
                    key not in expected and group["cutoff"] < "2024-12-31",
                    "Duplicate or ineligible development slot",
                )
                expected[key] = (group, arm, sha, D(reg["per_case"]))
    require(set(ledger["rows"]) == set(expected), "Missing or unplanned result")
    held = D(0)
    require(
        ledger.get("dispatch_hold", {})
        == {
            k: r["unresolved"] for k, r in ledger["rows"].items() if r.get("unresolved")
        },
        "Untracked provider reservation",
    )
    total_by_revision = {}
    for wave in ledger["reservations"]:
        require(
            1 <= len(wave) <= 3
            and len(set(wave)) == len(wave)
            and all(k in expected for k in wave),
            "Invalid hold group",
        )
        require(
            settled + held + sum(expected[k][-1] for k in wave) <= limit,
            "Simultaneous development holds exceed the authorization",
        )
        for k in wave:
            group, arm, sha, cap = expected.pop(k)
            row = ledger["rows"][k]
            t = row["ticket"]
            require(
                t["registration"] == sha
                and t["case"] == group["id"]
                and t["question"] == group["question"]
                and t["arm"] == arm
                and t["cutoff"] == group["cutoff"]
                and t["source_mode"] == "public-web"
                and D(t["cap_usd"]) == cap,
                "Development ticket mismatch",
            )
            spend, peak = charges(row["calls"], cap, seen, a["model_allowlist"])
            reserved = blocked(row, a["model_allowlist"], cap - spend)
            held += reserved
            require(
                spend == D(row["cost"])
                and max(peak, spend + reserved) == D(row["peak_required_usd"]),
                "Incorrect case totals",
            )
            if row["calls"]:
                require(
                    row["calls"][0]["stage"] == "orchestrator.plan"
                    and row["calls"][0]["request_sha256"]
                    == ledger["opening_requests"][k],
                    "Opening request drift",
                )
            rev = k.split("/")[0]
            total_by_revision[rev] = total_by_revision.get(rev, D(0)) + spend
            settled += spend
    require(not expected and settled + held <= limit, "Incomplete reconciliation")
    return {
        "settled_estimate_usd": str(settled),
        "outstanding_usd": str(held),
        "maximum_preparation_exposure_usd": str(settled + held),
        "permitted_new_spend_usd": "0",
        "calls": len(seen),
        "assignments": len(ledger["rows"]),
        "contract_probes_usd": initial["settled_estimate_usd"],
        "by_revision_usd": {k: str(v) for k, v in total_by_revision.items()},
        "remaining_incremental_usd": str(limit - settled - held),
        "opening_exposure_usd": str(opening),
        "closing_exposure_usd": str(opening + settled + held),
        "restricted_ceiling_usd": a["restricted_project_ceiling"],
        "legacy_hold_usd": a["opening_legacy_hold"],
        "status": "closed_with_hold" if held else "closed",
    }
