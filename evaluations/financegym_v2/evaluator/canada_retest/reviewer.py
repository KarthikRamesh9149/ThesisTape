"""Test the revised review request once on the already-written Canada draft."""

import argparse
import json
from decimal import Decimal
from pathlib import Path

from pydantic import ValidationError

from evaluations.financegym_v2 import test_spend, workflow
from evaluations.financegym_v2.evaluator import consequence_planner
from evaluations.financegym_v2.evidence import digest
from evaluations.financegym_v2.prompt_packet import pack_prompt
from scripts.sol_baseline import json_bytes

from . import diagnose, run

CASE = "canada-saved-draft"
TRANCHE = "nov26/canada-review-pilot"


def prepare(material):
    decision = diagnose.audit(material)
    check = decision["review_reservation"]["after"]
    if (
        material["state"] != "failed"
        or material["next_unbilled_stage"] != "review.initial"
        or not check["would_fit"]
    ):
        raise ValueError("The registered saved draft is required")
    raw = material["inputs"]["raw"]
    payload = json.loads(raw["input"])
    ticket = {
        "question": payload["question"],
        "cutoff": payload["cutoff"],
        "case": CASE,
        "arm": "team",
        "cap_usd": decision["remaining_assignment_usd"],
        "prompt_sha256": check["request_sha256"],
        "original_result_sha256": material["result_sha256"],
        "rendered_sha256": decision["restored_memo_sha256"],
    }
    plan = {
        "stage": "review.initial",
        "output_limit": check["limit_returned_by_meter"],
        "ceiling_usd": ticket["cap_usd"],
        "ticket_sha256": digest(json_bytes(ticket)),
        "protocol_sha256": digest((run.HERE / "review-protocol.md").read_bytes()),
    }
    reg = digest(json_bytes(plan))
    return {
        **plan,
        "registration": reg,
        "assignments": [{**ticket, "registration": reg}],
    }


def run_review(questions, expected, approved, provider):
    material = diagnose.frozen(questions)
    plan = prepare(material)
    raw = material["inputs"]["raw"]
    payload = json.loads(raw["input"])

    def result(task, output):
        try:
            grade = workflow.decode(output, workflow.Review, payload)
            failures = workflow.assess(
                payload["exact_memo"],
                material["inputs"]["blocks"],
                payload["compiler_issues"],
                payload["needs"],
                grade,
            )
        except (ValidationError, workflow.ModelContractError):
            review = {"status": "invalid-structure"}
        else:
            review = {
                "status": "valid",
                "grades": grade.model_dump(),
                "unresolved": failures,
            }
        return {
            **task.public(),
            "state": "withheld",
            "reasons": {"scope": ["Review of a saved draft only."]},
            "review_observation": review,
        }

    return consequence_planner.run_registered(
        plan,
        expected,
        approved,
        provider,
        tranche=TRANCHE,
        witness=run.HERE / "review-admission.json",
        request_for=lambda _: pack_prompt(raw),
        interpret=result,
        result_field="review_observation",
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["prepare", "funded-run"])
    p.add_argument("questions", type=Path)
    p.add_argument("--registration")
    p.add_argument("--authorized-usd", type=Decimal)
    args = p.parse_args()
    if args.action == "prepare":
        value = prepare(diagnose.frozen(args.questions))
    else:
        from scripts.sol_provider import OpenAIResponses, project_key

        value = run_review(
            args.questions,
            args.registration,
            args.authorized_usd,
            lambda: OpenAIResponses(
                project_key(test_spend.RUNS.parents[1] / ".env.local")
            ),
        )
    print(json.dumps(value, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
