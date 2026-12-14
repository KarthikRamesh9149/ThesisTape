"""One production planner call per registered question. No report generation or source access."""

import argparse
import json
from decimal import Decimal
from pathlib import Path

from pydantic import ValidationError

from evaluations.financegym.spend import report as historical
from scripts.disney_hulu_case import CaseError
from scripts.research_team import check_configuration, new_record
from scripts.run_checkpoint import own_run, publish
from scripts.sol_baseline import json_bytes
from scripts.sol_provider import BudgetExhausted
from scripts.team_meter import Meter

from .. import batch, checkpoint, pilot, test_spend, web_pilot, workflow
from ..evidence import digest
from . import consequence_study as study
from .gm_confirmation import _claim
from .paired_web_test import FUNDED_PROJECT_CAP, binding

CAP = Decimal("0.002")
COUNT = 24
MAXIMUM = COUNT * CAP
STAGE = "orchestrator.plan"
LIMIT = 1600
TRANCHE = "nov26/consequence-routing-pilot"


def prepare(questions):
    tickets = []
    for r in study.samples(questions)[24 : 24 + COUNT]:
        t = workflow.Task(r["question"], r["cutoff"])
        prompt = workflow.first_request(t, "team")
        tickets.append(
            {
                **r,
                "arm": "team",
                "case": r["task_id"],
                "cap_usd": str(CAP),
                "mode": "planner-only",
                "prompt_sha256": digest(json_bytes(prompt)),
            }
        )
    plan = {
        "stage": STAGE,
        "output_limit": LIMIT,
        "ceiling_usd": str(MAXIMUM),
        "tickets_sha256": digest(json_bytes(tickets)),
        "dataset_sha256": study.PUBLIC_SHA,
    }
    registration = digest(json_bytes(plan))
    return {
        **plan,
        "registration": registration,
        "assignments": [{**t, "registration": registration} for t in tickets],
    }


def result_for(task, output):
    try:
        plan = workflow.decode(output, workflow.Plan, task.public())
        needs = workflow.needs_for(task, plan)
        if workflow.supply_missing(task, needs):
            raise workflow.ModelContractError("Incomplete coverage")
    except (ValidationError, workflow.ModelContractError):
        projection = {"status": "invalid"}
    else:
        projection = {"status": "valid", "plan": plan.model_dump()}
    # This checkpoint never releases a memo. The separate field records planner usability.
    return {
        **task.public(),
        "state": "withheld",
        "reasons": {"scope": ["Planner-only experiment."]},
        "planner_result": projection,
    }


def launch(
    questions,
    expected,
    approved,
    provider_factory,
    *,
    root=test_spend.RUNS,
    archive=test_spend.ARCHIVE,
    witness=study.DATA / "admission.json",
    historical_spend=historical,
):
    return run_registered(
        prepare(questions),
        expected,
        approved,
        provider_factory,
        tranche=TRANCHE,
        witness=witness,
        root=root,
        archive=archive,
        historical_spend=historical_spend,
        request_for=lambda task: workflow.first_request(task, "team"),
        interpret=result_for,
        result_field="planner_result",
    )


def run_registered(
    plan,
    expected,
    approved,
    provider_factory,
    *,
    tranche,
    witness,
    request_for,
    interpret,
    result_field,
    root=test_spend.RUNS,
    archive=test_spend.ARCHIVE,
    historical_spend=historical,
):
    """Execute one frozen call per ticket, sharing the project budget, journal and replay rules."""
    if sum(Decimal(t["cap_usd"]) for t in plan["assignments"]) != Decimal(
        plan["ceiling_usd"]
    ):
        raise ValueError("Assignment ceilings do not match the registered maximum")
    if expected != plan["registration"] or approved != Decimal(plan["ceiling_usd"]):
        raise ValueError("Test requires the registered scope and ceiling")
    folder = root / tranche
    if any(p.is_symlink() for p in (root, folder.parent, folder, witness)):
        raise ValueError("Invalid test directory")
    folder.mkdir(parents=True, exist_ok=True)
    with test_spend.project_guard(root), own_run(folder):
        started = web_pilot._started(folder)
        batch._validate_journal(started, plan["assignments"], False)
        if (folder / "registration.json").exists():
            batch._registered(folder, plan)
        elif started or witness.exists() or list(folder.glob("*/*/run.json")):
            raise ValueError("Restore the original study registration")
        if witness.exists() and (
            len(started) != len(plan["assignments"])
            or json.loads(witness.read_bytes()) != binding(plan, started)
        ):
            raise ValueError("Restore the original study admission")
        rows = []
        seen = set()
        for t in plan["assignments"]:
            target = folder / t["case"] / t["arm"]
            config = checkpoint.configuration(t, ())
            record = checkpoint.saved_record(target, t)
            meter = result = None
            spent = Decimal(0)
            if record:
                check_configuration(record, config)
                meter = Meter(target, record, None, continuing=True)
                if set(record["calls"]) - {plan["stage"]}:
                    raise ValueError("Unexpected generation in single-call assignment")
                if record["calls"] and not witness.exists():
                    raise ValueError("Restore the paid study admission")
                result, spent, error = checkpoint.inspect(meter)
                if error and result is None:
                    task = workflow.Task(t["question"], t["cutoff"])
                    result, _ = checkpoint.finish(meter, checkpoint.failed(task, error))
                batch._track_ids(meter, seen)
            batch._check_started(started, t, meter)
            rows.append((t, meter, result, spent))
        remaining = sum(
            (Decimal(t["cap_usd"]) - spent for t, _, res, spent in rows if res is None),
            Decimal(0),
        )
        test_spend.check_commitment(tranche, remaining, root, archive)
        if remaining:
            prior = historical_spend()
            campaign = test_spend.report(root, archive)
            held = sum(Decimal(r["outstanding_usd"]) for r in (prior, campaign))
            if not pilot.fundable(
                project_limit=FUNDED_PROJECT_CAP,
                prior_settled=sum(
                    Decimal(r["settled_estimate_usd"]) for r in (prior, campaign)
                ),
                outstanding=held,
                other_allocations=Decimal(0),
                credits_available=test_spend.TEST_LIMIT
                - Decimal(campaign["settled_estimate_usd"])
                - held,
                approved=approved,
                requested=remaining,
            ):
                raise ValueError("Study exceeds project headroom")
        if not (folder / "registration.json").exists():
            batch._registered(folder, plan, create=True)
        enrolled = []
        for t, meter, res, _ in rows:
            if meter is None:
                target = folder / t["case"] / t["arm"]
                meter = Meter(
                    target,
                    new_record(
                        checkpoint.configuration(t, ()), target, Decimal(t["cap_usd"])
                    ),
                    None,
                )
            started[t["case"]] = meter.record["checkpoint_id"]
            enrolled.append((t, meter, res))
        publish(folder / "started.json", json_bytes(started))
        if not witness.exists():
            _claim(witness, binding(plan, started))
        provider = None
        outputs = {}
        for t, meter, res in enrolled:
            task = workflow.Task(t["question"], t["cutoff"])
            prompt = request_for(task)
            if digest(json_bytes(prompt)) != t["prompt_sha256"]:
                raise ValueError("Registered request changed after enrolment")
            if res is None or res["state"] != "failed":
                if not meter.record["calls"]:
                    if res is not None:
                        raise ValueError("Test result has no receipt")
                    if provider is None:
                        provider = provider_factory()
                    meter.provider = provider
                try:
                    output = meter(plan["stage"], prompt, plan["output_limit"])
                except BudgetExhausted as error:
                    rebuilt = checkpoint.failed(task, str(error))
                except CaseError:
                    failure = checkpoint.billed_output_failure(
                        meter.directory, meter.record
                    )
                    if failure is None:
                        raise
                    rebuilt = checkpoint.failed(task, failure)
                else:
                    rebuilt = interpret(task, output)
                if res is None:
                    res, _ = checkpoint.finish(meter, rebuilt)
                elif res != rebuilt:
                    raise ValueError("Test result differs from its confirmed response")
            outputs[t["case"]] = res.get(result_field, {"status": "failed"})
        return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "funded-run"])
    parser.add_argument("questions", type=Path)
    parser.add_argument("--registration")
    parser.add_argument("--authorized-usd", type=Decimal)
    args = parser.parse_args()
    if args.action == "prepare":
        value = prepare(args.questions)
    else:
        from scripts.sol_provider import OpenAIResponses, project_key

        value = launch(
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
