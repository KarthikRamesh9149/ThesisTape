"""Recheck the eight original drafts and their paid reviews without calling a provider."""

import json
import re
from collections import Counter

from scripts.sol_baseline import json_bytes

from .. import test_spend
from ..__main__ import offline
from ..evidence import ROOT, digest
from .forecast_handoff_replay import frozen_capture
from .review_replay import recheck


def marker_rejections(findings):
    reasons = (reason for field in findings.values() for reason in field)
    return dict(
        Counter(
            m[1]
            for reason in reasons
            if (m := re.match(r"Invalid question marker '([^']+)'\.", reason))
        )
    )


def replay():
    paid = json.loads((ROOT / "research/paired-transfer-results.json").read_bytes())
    root = test_spend.RUNS
    folder = root / "nov26/paired-transfer-pilot"
    plan = json.loads((folder / "registration.json").read_bytes())
    if plan["registration"] != paid["registration"]:
        raise ValueError("Different registration")
    archived = test_spend._archived(test_spend.ARCHIVE)
    previous = json.loads((ROOT / "research/paired-web-replay.json").read_bytes())
    if previous["paid_registration"] != plan["registration"]:
        raise ValueError("Previous replay covers a different registration")
    originals = {(r["case"], r["arm"]): r for r in previous["runs"]}
    rows = []
    for t in plan["assignments"]:
        path = folder / t["case"] / t["arm"]
        key, charge = test_spend._charge(path, root)
        if archived.get(key) != charge:
            raise ValueError("Private receipts do not match the sealed accounting")
        captured = frozen_capture(path, root, paid["candidate_commit"], "drafts")
        original = originals.pop((t["event"], t["arm"]))
        if digest(json_bytes(captured)) != original["captured_drafts_sha256"]:
            raise ValueError("Archived drafts differ from the previous replay")
        previous_attempts = {a["attempt"]: a for a in original["attempts"]}
        attempts = []
        for attempt in captured["attempts"]:
            item = recheck(attempt)
            old = previous_attempts.pop(item["attempt"])
            if any(
                item[k] != old[k]
                for k in (
                    "inputs_sha256",
                    "original_memo_sha256",
                    "reviewer_output_receipt_sha256",
                )
            ):
                raise ValueError("A paid input or its review changed")
            changed = item["original_memo_sha256"] != item["recompiled_memo_sha256"]
            if changed != (item["decision"] == "needs_new_review"):
                raise ValueError(
                    "A changed report must receive a fresh independent review"
                )
            attempts.append(
                {
                    "attempt": item["attempt"],
                    "original_decision": old["decision"],
                    "decision": item["decision"],
                    "original_memo_sha256": item["original_memo_sha256"],
                    "recompiled_memo_sha256": item["recompiled_memo_sha256"],
                    "inputs_sha256": item["inputs_sha256"],
                    "original_review_receipt_sha256": item[
                        "reviewer_output_receipt_sha256"
                    ],
                    "previous_question_marker_rejections": marker_rejections(
                        old["findings"]
                    ),
                    "current_question_marker_rejections": marker_rejections(
                        item["findings"]
                    ),
                }
            )
        if previous_attempts:
            raise ValueError("A previously reviewed draft was omitted")
        rows.append(
            {
                "case": t["event"],
                "arm": t["arm"],
                "original_state": captured["original_state"],
                "captured_drafts_sha256": digest(json_bytes(captured)),
                "attempts": attempts,
            }
        )
    if originals:
        raise ValueError("A previously reviewed assignment was omitted")
    return {
        "paid_registration": paid["registration"],
        "original_generation_commit": paid["candidate_commit"],
        "runs": rows,
        "additional_provider_calls": 0,
        "official_score": False,
        "interpretation": "A changed memo has no current independent grade. Repeated marker errors count individual diagnostics; they are not benchmark points.",
    }


if __name__ == "__main__":
    offline()
    print(json_bytes(replay()).decode(), end="")
