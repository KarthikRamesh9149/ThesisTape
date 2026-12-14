"""Check both previously reviewed Riksbank drafts against the current release rules."""

from scripts.run_checkpoint import load
from scripts.sol_baseline import json_bytes

from .. import test_spend
from ..__main__ import offline
from ..evidence import digest
from .forecast_handoff_replay import frozen_capture
from .review_replay import recheck

ENGINE = "f5980f1d131b936ae7c4221799d0bdda26dbbaaf"
REGISTRATION = "3f673f923c7d99a8cf4569e5512cae02fecc0a9d415c38ca9815ae7641e0a01a"
CAPTURE = "cb3f083172b428d75347ead4c108a191289edb1d40b50bb5cbed4bb5a0e6fc6b"


def replay():
    root = test_spend.RUNS
    folder = root / "nov26/signed-second-confirmation-pilot/event-e37e8e609a5e/team"
    record = load(folder / "run.json")
    key, charge = test_spend._charge(folder, root)
    if (
        record["state"] != "withheld"
        or record["ticket"]["registration"] != REGISTRATION
        or charge != test_spend._archived(test_spend.ARCHIVE).get(key)
    ):
        raise ValueError("The registered live decision or its receipts changed")
    original = frozen_capture(folder, root, ENGINE, "drafts")
    if digest(json_bytes(original)) != CAPTURE:
        raise ValueError("Original drafts, model reviews or dated inputs changed")
    attempts = []
    for attempt in original["attempts"]:
        checked = recheck(attempt)
        if checked["original_memo_sha256"] != checked["recompiled_memo_sha256"]:
            raise ValueError("The compiled report differs from its independent review")
        attempts.append(
            {
                k: checked[k]
                for k in (
                    "attempt",
                    "decision",
                    "findings",
                    "original_memo_sha256",
                    "reviewer_output_receipt_sha256",
                    "inputs_sha256",
                )
            }
        )
    return {
        "original_code": ENGINE,
        "registration": REGISTRATION,
        "capture_sha256": CAPTURE,
        "original_state": record["state"],
        "forecast_handoff": load(folder / "result.json")["forecast_handoff"],
        "additional_provider_calls": 0,
        "official_score": False,
        "attempts": attempts,
    }


if __name__ == "__main__":
    offline()
    print(json_bytes(replay()).decode(), end="")
