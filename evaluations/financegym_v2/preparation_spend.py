"""Re-price the closed development tranche. There is deliberately no dispatch entry point."""

import json
from decimal import Decimal

from scripts.disney_hulu_case import read_saved_file
from scripts.sol_provider import reservation_cost, usage_cost

from .evidence import ROOT, digest

BASE = ROOT / "research/preparation"
PINS = {
    "authority": "0d00e838d958a7b3f7c714f050657ae73c03023358f019c61245e723aa118b79",
    "receipts": "33db4accbf69986d0236fc8c0c3f00d1469710d0919ee43511bc0c42ac638af3",
}


def contract(base=BASE):
    docs = {}
    for name, expected in PINS.items():
        raw = read_saved_file(base / f"development-{name}.json")
        if digest(raw) != expected:
            raise ValueError("Changed preparation authority or receipts")
        docs[name] = json.loads(raw)
    auth, record = docs["authority"], docs["receipts"]
    if record["id"] != auth["id"] or not record["closed"]:
        raise ValueError("Reconcile the open preparation tranche")
    total = maximum = Decimal(0)
    ids = set()
    requests = dict(auth["generation_hashes"])
    for call in record["calls"]:
        model = call["model"]
        cap = reservation_cost(
            auth["maximum_input_per_call"], auth["maximum_output_per_call"], model
        )
        price = usage_cost(call["provider"], expected_model=model)
        if (
            requests.pop(model, None) != call["sha256"]
            or call["response_hash"] in ids
            or Decimal(call["held"])
            or call["status"] != "completed"
            or Decimal(call["settled"]) != price
            or price > cap
        ):
            raise ValueError("Unreconciled preparation call")
        ids.add(call["response_hash"])
        total += price
        maximum += cap
    headroom = (
        Decimal(auth["prior_ceiling_usd"])
        - Decimal(auth["prior_estimate_usd"])
        - Decimal(auth["prior_hold_usd"])
    )
    if (
        requests
        or Decimal(record["initial_commitment"]) != maximum
        or maximum
        > min(
            headroom,
            Decimal(auth["incremental_limit_usd"]),
            Decimal(auth["funded_study_limit_usd"]),
        )
    ):
        raise ValueError("Preparation exceeded its authority")
    return {
        "settled_estimate_usd": str(total),
        "outstanding_usd": "0",
        "calls": len(ids),
        "remaining_incremental_usd": str(
            Decimal(auth["incremental_limit_usd"]) - total
        ),
        "remaining_prior_ceiling_usd": str(headroom - total),
        "status": "closed",
    }


def report(base=BASE):
    from . import quality_account

    return quality_account.report(base, contract(base))


def require_reconciled(*, as_recorded=False):
    """Preserve the original close. Only the verified provider evidence can settle it."""
    record = report()
    if not Decimal(record["outstanding_usd"]):
        return record
    if as_recorded:
        raise ValueError(
            "Reconcile the open preparation dispatch before any new funded work"
        )
    from . import provider_settlement

    proof = provider_settlement.verify()
    if (
        Decimal(record["outstanding_usd"]) != Decimal(proof["preparation_reserved_usd"])
        or Decimal(record["legacy_hold_usd"]) != Decimal(proof["legacy_reserved_usd"])
        or proof["incremental_charge_usd"] != "0"
        or proof["unmatched_usd"] != "0"
    ):
        raise ValueError("The provider evidence cannot settle these reservations")
    return {
        "settled_estimate_usd": record["settled_estimate_usd"],
        "outstanding_usd": proof["unmatched_usd"],
        "status": "closed_reconciled",
        "permitted_new_spend_usd": "0",
        "settlement": proof,
        "as_recorded": record,
    }


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
