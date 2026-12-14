"""One closed development authority. This file contains no provider or launch path."""

import argparse
import subprocess
from decimal import Decimal as D
from pathlib import Path

from scripts.sol_baseline import PROJECT_ROOT, json_bytes
from scripts.sol_provider import LUNA, MODEL, reservation_cost, usage_cost

from ....financegym import spend
from ... import pilot, preparation_spend, test_spend
from ...evidence import digest
from ...quality_account import pinned, require

DOCS = Path(__file__).resolve().parents[2] / "research/repair21"
ID = "TT-21-20261212"
MANIFEST = "2a0920140012e6df0e9b2ff4568d6ca7a1b2d0a2958ac2067b64f8250566c2aa"
TREE = "e933215ad18c9ec577f0f8a948abdc992af8cc1dd5b74a210b6fa9079565125a"
CLOSED = "118c327b5928a44639a10acfe11053c2b74ceeb71e59b54d604e83192df5d633"
OLD = D("146.360122600")
BOUND = min(OLD + D(5), D("151.360122600"))


def plan():
    """An updated engine can never use the earlier workflow's plan."""
    rules, slots = recorded_schedule()
    require(rules["registration"] == pilot.registration(), "Changed plan or workflow")
    return rules, slots


def recorded_schedule():
    """Read-only reconstruction of unattempted slots for the exact closed study."""
    rules = pinned(DOCS / "manifest.json", MANIFEST)
    closed = pinned(DOCS / "closed.json", CLOSED)
    require(
        rules["version"] == closed["id"] == ID
        and closed["state"] == "closed"
        and closed["manifest_sha256"] == MANIFEST
        and closed["registration"] == rules["registration"]
        and closed["engine"] == rules["engine"]
        and closed["remaining_authority"] == "0",
        "Expected the original retired window",
    )
    slots = {}
    for event in rules["events"]:
        for arm in event["order"]:
            slot = "/".join((event["wave"], event["name"], arm))
            require(
                slot not in slots and event["wave"] in rules["maximum"],
                "Invalid test assignment",
            )
            slots[slot] = digest(
                json_bytes(
                    [ID, slot, event["question"], event["date"], rules["registration"]]
                )
            )
    require(len(slots) == 15 and len(set(slots.values())) == 15, "Duplicate slot")
    require(closed["results"] == _unattempted(slots), "Changed closed assignments")
    return rules, slots


def _unattempted(slots):
    return {
        k: {"identity": identity, "status": "unattempted", "pair_result": None}
        for k, identity in slots.items()
    }


def locked_summary():
    """Caller holds the original exclusive project and paired-test locks."""
    rules, slots = recorded_schedule()
    prior = (
        spend.report(),
        test_spend.report(require_terminal=True),
        preparation_spend.report(),
    )
    amounts = [D(p["settled_estimate_usd"]) for p in prior]
    holds = [D(p["outstanding_usd"]) for p in prior]
    require(
        amounts == list(map(D, ["138.9301349", "3.9863839", "3.4340723"]))
        and holds == list(map(D, ["0.008229375", "0", "0.001302125"]))
        and sum(amounts) + sum(holds) == OLD
        and prior[2]["status"] == "closed_with_hold",
        "Opening journals changed",
    )
    try:
        # The original window predates the later provider exports. Reproduce
        # the exact decision it took without reopening that closed authority.
        preparation_spend.require_reconciled(as_recorded=True)
    except ValueError as exc:
        if (
            str(exc)
            != "Reconcile the open preparation dispatch before any new funded work"
        ):
            raise
        reason = str(exc)
    else:
        raise ValueError("Conditions changed. Closed authority may never be reopened")
    return {
        "id": ID,
        "checkout_sha256": TREE,
        "manifest_sha256": MANIFEST,
        "engine": rules["engine"],
        "registration": rules["registration"],
        "state": "closed",
        "block": reason,
        "results": _unattempted(slots),
        "opening": str(OLD),
        "ceiling": str(BOUND),
        "settled_prior": str(sum(amounts)),
        "reserved_prior": [str(holds[0]), str(holds[2])],
        "generation_count": 0,
        "charges": [],
        "settled": "0",
        "open_commitments": "0",
        "unused_retired": "5.00",
        "remaining_authority": "0",
        "closing": str(OLD),
    }


def _verify_local_closure(local, data):
    """Check the original private ledger without publishing its balance or digest."""
    original = subprocess.check_output(
        [
            "git",
            "--no-replace-objects",
            "cat-file",
            "blob",
            (
                "81368ed1941a3c902e43bb7232a275adcbfde264"
                ":evaluations/financegym_v2/research/repair21/closed.json"
            ),
        ],
        cwd=PROJECT_ROOT,
    )
    record = pinned(local, digest(original))
    del record["conditional_owner_estimate"]
    require(json_bytes(record) == data, "Closure differs from public records")


def seal():
    """Recheck existing records. Never grant, top up, clear or modify a reservation."""
    require(
        digest(str(PROJECT_ROOT.resolve()).encode()) == TREE,
        "Not the original checkout",
    )
    with test_spend.project_guard():
        data = json_bytes(locked_summary())
        local = test_spend.RUNS / (ID + "-closed.json")
        _verify_local_closure(local, data)
        require(
            json_bytes(pinned(DOCS / "closed.json", CLOSED)) == data,
            "Already sealed with a different history",
        )
        return digest(data)


def exposure(slots, rules, rows):
    """Offline consistency proof for hypothetical reservations. No storage or dispatch."""
    seen = set()
    waves = {w: D(0) for w in rules["maximum"]}
    receipts = set()
    for slot, row in rows.items():
        require(
            slot in slots and row["identity"] == slots[slot] and slot not in seen,
            "Not on the frozen schedule",
        )
        seen.add(slot)
        cap = D(rules["usd_per_assignment"])
        charged = D(0)
        unresolved = False
        stages = set()
        for call in row["calls"]:
            stage = call["stage"]
            require(
                not unresolved
                and stage not in stages
                and stage
                in {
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
                },
                "Unknown or duplicate stage or unresolved call",
            )
            stages.add(stage)
            model = (
                LUNA
                if slot.endswith("/adaptive")
                and stage.startswith(("orchestrator.", "research."))
                else MODEL
            )
            require(
                model == call["model"]
                and set(call) == {"model", "stage", "input", "output", "response"},
                "Unexpected model, tool or charge",
            )
            upper = reservation_cost(call["input"], call["output"], model)
            require(charged + upper <= cap, "Cap exceeded")
            response = call["response"]
            if not response:
                charged += upper
                unresolved = True
            else:
                amount = usage_cost(response, expected_model=model)
                uid = response["id"]
                require(
                    uid
                    and uid not in receipts
                    and response["status"] == "completed"
                    and response["usage"]["output_tokens"] <= call["output"]
                    and response["usage"]["input_tokens"] <= call["input"]
                    and amount <= upper,
                    "Unsettled or duplicate generation",
                )
                receipts.add(uid)
                charged += amount
        require(row["state"] in {"open", "closed"}, "Unknown state")
        if row["state"] == "closed":
            require(stages and not unresolved, "No confirmed settlement")
        waves[slot[0]] += charged if row["state"] == "closed" else cap
    require(
        all(a <= D(rules["maximum"][w]) for w, a in waves.items())
        and OLD + sum(waves.values()) <= BOUND,
        "Excess exposure",
    )
    return sum(waves.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify-closed", action="store_true", required=True)
    parser.parse_args()
    print(seal())
