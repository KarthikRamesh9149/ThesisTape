"""Account for the closed development screen before any official batch dispatch."""

from decimal import Decimal as D

from scripts.run_checkpoint import load_receipt, receipt_path
from scripts.sol_baseline import json_bytes
from scripts.team_meter import verify_ledger

from .evidence import digest
from .quality_account import pinned, require
from .test_spend import RUNS

POOL = "164fbea055ac5877fa4f9ef8e26244fc8d318ed1bdfd0b58ed5dfc5b6dae3ec1"
SCREEN = "721418e54494b96fc16a238d4cc487dc56b3a07d7ab1d337760bd82ec1ed0606"
CONTINGENCY = D(12)
PROJECT_LIMIT = D("241.8792930")


def reconcile(prior, root=RUNS):
    """Require all sealed attempts and their original receipts, including unreleased work."""
    pool = pinned(root / "TT-POOL-20261213-95.json", POOL)
    screen = pinned(root.parent / "dec14-last/all-attempts.json", SCREEN)
    carried = sum(D(c) for c in pool["carried"].values())
    require(
        prior == D(pool["opening_excluding_carried"]) + carried
        and carried == D(pool["already_committed"]) == D(screen["previous"])
        and D(pool["contingency"]) == CONTINGENCY
        and PROJECT_LIMIT == D(pool["opening_excluding_carried"]) + D(pool["ceiling"]),
        "The opening balance or shared authority has changed",
    )
    total = D(0)
    slots, requests, responses = set(), set(), set()
    roots = set()
    for group, suffix in (
        ("screen", ""),
        ("remaining", "-remaining"),
        ("four", "-slots-05-12"),
        ("last", "-slot12"),
    ):
        proof = screen["proofs"][group]
        # Each continuation contains a suffix of the original allocation.
        # Only admitted, sealed rows count as spend.
        folder = root / (pool["screen"] + suffix)
        pinned(folder.with_name(folder.name + "-closed.json"), proof["close"])
        roots.add(folder)
        plan = pinned(folder / "registration.json", proof["registration"])
        journal = pinned(folder / "journal.json", proof["close"])
        require(
            journal["closed"]
            and journal["pending"] is None
            and D(journal["reserved"]) == 0
            and journal["pool_hash"] == POOL
            and plan["pool_hash"] == POOL
            and journal["registration"] == proof["registration"],
            "Unresolved or unbound development spending",
        )
        subtotal = D(0)
        admitted = set()
        for row in journal["rows"]:
            arm = row["slot"].split("/")[1]
            path = folder / arm / row["slot"]
            record = pinned(path / "run.json", row["record_sha256"])
            pinned(path / "result.json", row["result_sha256"])
            admitted.add(path / "run.json")
            cost, held = verify_ledger(record, partial=True)
            require(
                not held
                and row["slot"] not in slots
                and cost == D(row["cost"])
                and len(record["calls"]) == len(row["calls"]),
                "Duplicated or unresolved attempt",
            )
            slots.add(row["slot"])
            for item in row["calls"]:
                call = record["calls"][item["stage"]]
                doc = load_receipt(receipt_path(path, item["stage"]))
                ids = doc["ids"]
                require(
                    digest(json_bytes(doc))
                    == item["receipt_sha256"]
                    == call["receipt_sha256"]
                    and doc["provider"] == call["provider"]
                    and doc["request_sha256"] == call["request_sha256"]
                    and ids["request_id"] not in requests
                    and ids["response_id"] not in responses,
                    "Missing, changed or repeated screen receipt",
                )
                requests.add(ids["request_id"])
                responses.add(ids["response_id"])
            subtotal += cost
        require(
            set(folder.rglob("run.json")) == admitted
            and subtotal == D(journal["settled"]) == D(proof["cost"]),
            "Unexpected screen assignment or settlement",
        )
        total += subtotal
    require(
        {p for p in root.glob(pool["screen"] + "*") if p.is_dir()} == roots
        and len(requests) == screen["calls"]
        and len(slots) == screen["assigned"]
        and total == D(screen["study_cost"]) <= D(pool["screen_limit"])
        and PROJECT_LIMIT - prior - total == D(screen["available_ceiling"])
        and D(screen["held"]) == 0,
        "Screen totals do not reconcile",
    )
    return prior + total
