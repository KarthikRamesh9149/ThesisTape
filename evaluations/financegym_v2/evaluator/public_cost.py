"""Reprice the recorded reservations of all full public-web attempts in the sealed test ledger."""

from collections import Counter
from decimal import Decimal

from scripts.run_checkpoint import load
from scripts.sol_baseline import json_bytes

from .. import checkpoint, test_spend, workflow
from ..__main__ import offline
from .pilot_cost import commitments

CAPS = (Decimal("0.15"), Decimal("0.16875"), Decimal("0.25"))


def audit(root=test_spend.RUNS, archive=test_spend.ARCHIVE):
    sealed = test_spend._archived(archive)
    rows, live = test_spend._merged(root, archive)
    if rows != sealed or live.keys() != sealed.keys():
        raise ValueError(
            "Reproducing the study requires all sealed private test receipts"
        )
    attempts, groups = [], Counter()
    for key, charge in sorted(rows.items(), key=lambda item: item[1]["path"]):
        if charge["state"] not in checkpoint.TERMINAL or Decimal(charge["held"]):
            raise ValueError("The audit needs settled, terminal experiments")
        folder = root / charge["path"]
        record = load(folder / "run.json")
        if test_spend._digest(record) != charge["evidence_sha256"]:
            raise ValueError("The paid checkpoint changed during the audit")
        ticket, calls = record["ticket"], record["calls"]
        if ticket.get("mode") == "planner-only":
            groups["planner_only"] += 1
            continue
        if "orchestrator.plan" not in calls:
            groups["isolated_review_or_recovery"] += 1
            continue
        if ticket.get("source_mode", "registered") != "public-web":
            groups["fixed_documents"] += 1
            continue
        groups["public_web_primary"] += 1
        required = commitments(record)
        peak = max(required, key=required.get)
        reviewers = []
        for stage, c in calls.items():
            if stage.startswith(("review.initial", "review.recheck")) and c.get(
                "output"
            ):
                workflow.Review.model_validate_json(c["output"])
                reviewers.append(stage)
        attempts.append(
            {
                "assignment": charge["path"],
                "arm": ticket["arm"],
                "question_sha256": test_spend._digest(
                    [ticket["question"], ticket["cutoff"]]
                ),
                "sealed_charge": key,
                "state": charge["state"],
                "settled_usd": charge["settled"],
                "recorded_reviews": sorted(reviewers),
                "peak_stage": peak,
                "peak_required_usd": str(required[peak]),
                "first_stage_above": {
                    str(cap): next(
                        (s for s, usd in required.items() if usd > cap), None
                    )
                    for cap in CAPS
                },
            }
        )
    by_arm = {}
    for arm in ("team", "single"):
        enrolled = [a for a in attempts if a["arm"] == arm]
        by_arm[arm] = {
            "attempts": len(enrolled),
            "distinct_questions": len({a["question_sha256"] for a in enrolled}),
            "states": dict(Counter(a["state"] for a in enrolled)),
            "with_completed_independent_review": sum(
                bool(a["recorded_reviews"]) for a in enrolled
            ),
            "at_case_cap": {
                str(cap): {
                    "recorded_calls_fit": sum(
                        a["first_stage_above"][str(cap)] is None for a in enrolled
                    ),
                    "reviewed_sequences_fit": sum(
                        bool(a["recorded_reviews"])
                        and a["first_stage_above"][str(cap)] is None
                        for a in enrolled
                    ),
                    "released_sequences_fit": sum(
                        a["state"] in {"complete", "qualified"}
                        and a["first_stage_above"][str(cap)] is None
                        for a in enrolled
                    ),
                }
                for cap in CAPS
            },
        }
    return {
        "scope": "Exact paid reservations and settled costs across historical candidates. A budget can accommodate the recorded calls of an unfinished report; release is counted separately. Different output limits can change model responses. The middle amount is the nominal pool average, not an individual ticket entitlement.",
        "campaign": test_spend._summary(rows),
        "groups": dict(groups),
        "by_arm": by_arm,
        "attempts": attempts,
        "new_provider_calls": 0,
    }


if __name__ == "__main__":
    offline()
    print(json_bytes(audit()).decode(), end="")
