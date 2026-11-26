"""Verify the separate saved-draft review, historical output volumes and final funding boundary."""

import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from evaluations.financegym_v2 import review_budget, test_spend, workflow
from evaluations.financegym_v2.evidence import digest
from evaluations.financegym_v2.prompt_packet import pack_prompt
from scripts.run_checkpoint import load
from scripts.sol_baseline import generation_request, json_bytes
from scripts.sol_provider import MODEL, reservation_cost
from scripts.team_meter import funded_limit

from . import diagnose, reviewer, run


def audit(questions):
    archive = test_spend._archived(test_spend.ARCHIVE)
    rows = defaultdict(list)
    for key, charge in archive.items():
        folder = test_spend.RUNS / charge["path"]
        if test_spend._charge(folder, test_spend.RUNS) != (key, charge):
            raise ValueError("Study receipt differs from the sealed test ledger")
        record = load(folder / "run.json")
        for stage, call in record["calls"].items():
            if stage in ("review.initial", "review.recheck") and call.get("output"):
                parsed = workflow.Review.model_validate_json(call["output"])
                rows[len(parsed.checks)].append(
                    call["provider"]["usage"]["output_tokens"]
                )
    directory = test_spend.RUNS / reviewer.TRANCHE / reviewer.CASE / "team"
    paid = load(directory / "run.json")
    result = load(directory / "result.json")
    ((stage, call),) = paid["calls"].items()
    if (
        stage != "review.initial"
        or result["state"] != "failed"
        or call["provider"]["status"] != "incomplete"
    ):
        raise ValueError("Different observed review result")
    trial = json.loads(
        (run.HERE.parents[1] / "research/canada-review-budget.json").read_text()
    )
    material = diagnose.frozen(questions)
    prompt = pack_prompt(material["inputs"]["raw"])
    expected = generation_request(prompt, max_output_tokens=call["max_output_tokens"])
    if (
        digest(json_bytes(expected)) != call["request_sha256"]
        or digest(json_bytes(prompt)) != paid["ticket"]["prompt_sha256"]
    ):
        raise ValueError("Confirmed generation used a different review packet")
    counts = call["input_tokens_preflight"]
    if (
        counts != trial["review_reservation"]["after"]["input_tokens"]
        or call["provider"]["usage"]["output_tokens"] != call["max_output_tokens"]
    ):
        raise ValueError("Review did not use its registered allowance")
    funding = {}
    for ceiling in (run.CAP, Decimal("0.15"), Decimal("0.25")):
        avail = ceiling - Decimal(trial["settled_usd"])
        minimum = reservation_cost(counts, review_budget.MIN_OUTPUT, MODEL)
        out = funded_limit(stage, MODEL, counts, avail, 2700)
        full = reservation_cost(counts, 2700, MODEL)
        funding[str(ceiling)] = {
            "after_the_same_paid_draft_usd": str(avail),
            "meets_admission_floor": avail >= minimum,
            "funds_full_2700": avail >= full,
            "full_reservation_usd": str(full),
            "admissible_output_tokens": out if avail >= minimum else 0,
        }
    return {
        "case": "Canada saved draft, reviewer-only",
        "state": result["state"],
        "provider_status": call["provider"]["status"],
        "input_tokens": counts,
        "allotted_output_tokens": call["max_output_tokens"],
        "used_output_tokens": call["provider"]["usage"]["output_tokens"],
        "settled_usd": paid["estimated_model_cost_usd"],
        "cumulative_case_spend_usd": str(
            Decimal(paid["estimated_model_cost_usd"]) + Decimal(trial["settled_usd"])
        ),
        "valid_review": False,
        "usable_original_reviews": sum(map(len, rows.values())),
        "completed_output_tokens_by_item_count": {
            k: {"n": len(v), "min": min(v), "max": max(v)}
            for k, v in sorted(rows.items())
        },
        "primary_admission_floor": review_budget.MIN_OUTPUT,
        "case_funding_rehearsal": funding,
    }


if __name__ == "__main__":
    from evaluations.financegym_v2.__main__ import offline

    offline()
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("questions", type=Path)
    print(json.dumps(audit(parser.parse_args().questions), indent=2))
