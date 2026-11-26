"""Recheck the eight original drafts and their paid reviews without calling a provider."""

import json

from scripts.sol_baseline import json_bytes

from .. import test_spend
from ..__main__ import offline
from ..evidence import ROOT, digest
from .forecast_handoff_replay import frozen_capture
from .review_replay import recheck


def replay():
    paid = json.loads((ROOT / "research/paired-transfer-results.json").read_bytes())
    root = test_spend.RUNS
    folder = root / "nov26/paired-transfer-pilot"
    plan = json.loads((folder / "registration.json").read_bytes())
    if plan["registration"] != paid["registration"]:
        raise ValueError("Different registration")
    archived = test_spend._archived(test_spend.ARCHIVE)
    rows = []
    for t in plan["assignments"]:
        path = folder / t["case"] / t["arm"]
        key, charge = test_spend._charge(path, root)
        if archived.get(key) != charge:
            raise ValueError("Private receipts do not match the sealed accounting")
        captured = frozen_capture(path, root, paid["candidate_commit"], "drafts")
        attempts = []
        for attempt in captured["attempts"]:
            item = recheck(attempt)
            if item["original_memo_sha256"] != item["recompiled_memo_sha256"]:
                raise ValueError(
                    "A different report would need fresh independent review"
                )
            attempts.append(
                {
                    k: item[k]
                    for k in (
                        "attempt",
                        "decision",
                        "findings",
                        "original_memo_sha256",
                        "inputs_sha256",
                        "reviewer_output_receipt_sha256",
                    )
                }
            )
        rows.append(
            {
                "case": t["event"],
                "arm": t["arm"],
                "original_state": captured["original_state"],
                "captured_drafts_sha256": digest(json_bytes(captured)),
                "attempts": attempts,
            }
        )
    return {
        "paid_registration": paid["registration"],
        "original_generation_commit": paid["candidate_commit"],
        "runs": rows,
        "additional_provider_calls": 0,
        "official_score": False,
    }


if __name__ == "__main__":
    offline()
    print(json_bytes(replay()).decode(), end="")
