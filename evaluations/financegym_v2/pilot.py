"""Prepare paired assignments offline. No credential loading or provider default in this module."""

import json
import random
from decimal import Decimal
from importlib.metadata import version
from pathlib import Path
from statistics import mean

from pydantic import ValidationError

from scripts.research_team import check_configuration, new_record
from scripts.run_checkpoint import load, own_run, publish
from scripts.sol_baseline import json_bytes
from scripts.sol_provider import MODEL_RATES, BudgetExhausted
from scripts.team_meter import Meter, verify_ledger

from .evidence import CACHE, ROOT, day, digest, local_passages
from .workflow import Task, first_request, release, research

PER_ARM = Decimal("0.25")
PILOT_ENVELOPE = Decimal(10)
FULL_ENVELOPE = Decimal(60)
RESERVE = Decimal(5)
SEED = 20261124


def registration():
    inputs = [
        ROOT / n
        for n in (
            "workflow.py",
            "evidence.py",
            "gateway.py",
            "pilot.py",
            "editions.json",
            "pilot-cases.json",
        )
    ]
    # Freeze scoring and outcome keys with the experiment. Only the digest is put on a ticket;
    # the agent-facing first request contains the question, cutoff and declared comparison rule.
    inputs.extend(
        ROOT / "evaluator" / n
        for n in (
            "scoring.py",
            "checks.py",
            "grade.py",
            "criteria.json",
            "editions.json",
        )
    )
    inputs.extend(sorted((ROOT.parents[1] / "scripts").glob("*.py")))
    return digest(
        json_bytes(
            {
                "files": {
                    p.relative_to(ROOT.parents[1]).as_posix(): digest(p.read_bytes())
                    for p in inputs
                },
                "versions": {k: version(k) for k in ("pydantic", "pypdf")},
                "rates": MODEL_RATES,
            }
        )
    )


def schedule():
    tasks = json.loads((ROOT / "pilot-cases.json").read_bytes())
    reg = registration()
    rows = []
    rng = random.Random(SEED)
    for row in tasks:
        task = Task(row["question"], row["cutoff"])
        arms = ["single", "team"]
        rng.shuffle(arms)
        for arm in arms:
            prompt = first_request(task, arm)
            rows.append(
                {
                    "case": row["id"],
                    "arm": arm,
                    "question": task.question,
                    "cutoff": task.cutoff,
                    "family": row["family"],
                    "cap_usd": str(PER_ARM),
                    "registration": reg,
                    "first_request_sha256": digest(json_bytes(prompt)),
                }
            )
    if len(rows) != 8 or len({(r["case"], r["arm"]) for r in rows}) != 8:
        raise ValueError("Invalid paired registrations")
    return rows


def prepare():
    rows = schedule()
    return {
        "phase": "awaiting separately authorized generations",
        "assignments": rows,
        "actual_calls": 0,
        "maximum_first_pilot_usd": str(len(rows) * PER_ARM),
        "later_pilot_funds_usd": str(PILOT_ENVELOPE - len(rows) * PER_ARM),
        "tentative_full_run_usd": str(FULL_ENVELOPE),
        "contingency_usd": str(RESERVE),
        "full_run_per_question_usd": str(FULL_ENVELOPE / 400),
    }


def fundable(
    *,
    project_limit,
    prior_settled,
    outstanding,
    other_allocations,
    credits_available,
    approved,
    requested,
):
    amounts = [
        project_limit,
        prior_settled,
        outstanding,
        other_allocations,
        credits_available,
        approved,
        requested,
    ]
    if (
        not all(isinstance(x, Decimal) and x.is_finite() and x >= 0 for x in amounts)
        or requested <= 0
    ):
        raise ValueError("Invalid funding amounts")
    return requested <= min(
        project_limit - prior_settled - outstanding - other_allocations,
        credits_available,
        approved,
    )


def run_assignment(row, directory, provider, corpus):
    """A controlled experiment over identical dated editions. The scheduler/operator owns tranche authorization."""
    if provider is None or row not in schedule():
        raise ValueError("An explicit provider and registered assignment are required")
    directory = Path(directory)
    task = Task(row["question"], row["cutoff"])
    candidates = tuple(corpus)
    if any(day(p.available) > day(task.cutoff) for p in candidates):
        raise ValueError("Pilot corpus was not prefiltered")
    corpus_hash = digest(json_bytes([p.public() for p in candidates]))
    cfg = {
        "experiment": "financegym-v2-paired",
        "ticket": row,
        "corpus_sha256": corpus_hash,
    }
    # A canonical per-arm path and exclusive lock prevent duplicated dispatch on resume.
    if directory.name != row["arm"] or directory.parent.name != row["case"]:
        raise ValueError("Unexpected pilot assignment path")
    directory.parent.mkdir(parents=True, exist_ok=True)
    with own_run(directory.parent):
        exists = (directory / "run.json").is_file()
        record = (
            load(directory / "run.json")
            if exists
            else new_record(cfg, directory, PER_ARM)
        )
        if exists:
            check_configuration(record, cfg)
            if Decimal(record["budget_usd"]) != PER_ARM:
                raise ValueError("Pilot cap changed")
        if exists and record["state"] == "failed":
            result = load(directory / "result.json")
            paid, pending = verify_ledger(record, partial=True)
            if pending or digest(json_bytes(result)) != record.get("result_sha256"):
                raise ValueError("Invalid terminal failure receipt")
            return result, paid
        meter = Meter(directory, record, provider, continuing=exists)
        if exists:
            meter.restore()
        try:
            result = research(
                task, lambda jobs, cutoff: candidates, meter, arm=row["arm"]
            )
        except (BudgetExhausted, ValidationError) as error:
            result = {
                **task.public(),
                "state": "failed",
                "reasons": {"assignment": [type(error).__name__]},
            }
        if result["state"] in {"complete", "qualified"}:
            release(result)
        paid, pending = verify_ledger(record, partial=result["state"] == "failed")
        if pending:
            raise ValueError("Pilot has pending reservations")
        publish(directory / "result.json", json_bytes(result))
        record["state"] = result["state"]
        record["result_sha256"] = digest(json_bytes(result))
        meter.save()
        return result, paid


def paired_gate(rows, *, expected_ids, seed=SEED):
    """Descriptive paired bootstrap across events, including failures; never estimates an official grade."""
    if not expected_ids or len(set(expected_ids)) != len(expected_ids):
        raise ValueError("Invalid registered cohort")
    expected = {(i, a) for i in expected_ids for a in ("single", "team")}
    if len(rows) != len(expected) or {(r["case"], r["arm"]) for r in rows} != expected:
        raise ValueError("Missing or duplicated paired outcomes")
    diffs = []
    cost = []
    for cid in sorted(expected_ids):
        pair = {r["arm"]: r for r in rows if r["case"] == cid}
        for r in pair.values():
            if any(
                type(r[k]) not in (int, float) or not 0 <= r[k] <= 1
                for k in ("pre", "post")
            ):
                raise ValueError("Invalid blinded proxy grades")
            if r["status"] not in {"complete", "qualified", "withheld", "failed"} or (
                r["status"] in {"failed", "withheld"} and (r["pre"] or r["post"])
            ):
                raise ValueError("Withheld or failed assignments score zero")
            amount = Decimal(r["cost_usd"])
            if not amount.is_finite() or amount < 0:
                raise ValueError("Missing measured cost")
        cost.append(Decimal(pair["team"]["cost_usd"]))
        diffs.append(
            tuple(pair["team"][k] - pair["single"][k] for k in ("pre", "post"))
        )
    rng = random.Random(seed)

    def interval(values):
        draws = sorted(mean(rng.choices(values, k=len(values))) for _ in range(2000))
        return [round(draws[49], 4), round(draws[1949], 4)]

    interval_pre = interval([x for x, _ in diffs])
    interval_post = interval([y for _, y in diffs])
    return {
        "events": len(diffs),
        "pre_paired_difference": mean(x for x, _ in diffs),
        "post_paired_difference": mean(y for _, y in diffs),
        "pre_interval": interval_pre,
        "post_interval": interval_post,
        "mean_team_usd": str(sum(cost) / len(cost)),
        "extrapolated_400_usd": str(400 * sum(cost) / len(cost)),
        "enough_for_broader_trial": all(r["status"] == "complete" for r in rows)
        and sum(x for x, _ in diffs) >= 0
        and sum(y for _, y in diffs) > 0,
        "authorizes_full_run": False,
    }


def launch(
    project_cap,
    credits,
    authorized,
    expected_registration,
    make_provider,
    *,
    directory=ROOT.parents[1] / "runs/financegym-v2/paired",
    accounting=None,
    cache=CACHE,
):
    """Fund just the four registered pairs. Reconcile earlier assignments before any new dispatch."""
    from evaluations.financegym.spend import report

    rows = schedule()
    if expected_registration != rows[0]["registration"]:
        raise ValueError("Pilot code, inputs or registration changed since preparation")
    directory.mkdir(exist_ok=True, parents=True)
    with own_run(directory):
        earlier = (accounting or report)()
        spent = Decimal(0)
        left = Decimal(0)
        for row in rows:
            path = directory / row["case"] / row["arm"] / "run.json"
            if not path.exists():
                left += PER_ARM
                continue
            record = load(path)
            if record["ticket"] != row or Decimal(record["budget_usd"]) != PER_ARM:
                raise ValueError(
                    "Different registered pilot already occupies this directory"
                )
            paid, pending = verify_ledger(record, partial=True)
            spent += paid
            if pending:
                # Reconcile local receipts without constructing a transport or redispatching.
                with own_run(path.parent.parent):
                    meter = Meter(path.parent, record, None, continuing=True)
                    meter.restore()
                paid_after, _ = verify_ledger(record, partial=True)
                spent += paid_after - paid
                paid = paid_after
            if (
                record["state"] not in {"complete", "qualified", "failed", "withheld"}
                or not (path.parent / "result.json").is_file()
            ):
                left += PER_ARM - paid
        if left and not fundable(
            project_limit=project_cap,
            prior_settled=Decimal(earlier["settled_estimate_usd"]) + spent,
            outstanding=Decimal(earlier["outstanding_usd"]),
            other_allocations=Decimal(1),
            credits_available=credits,
            approved=authorized - spent,
            requested=left,
        ):
            raise ValueError(
                "Remaining registered assignments exceed confirmed funding"
            )
        # Verify every case input before charging for a single case.
        libraries = {
            r["cutoff"]: local_passages(r["cutoff"], cache)
            for r in rows
            if r["arm"] == "single"
        }
        provider = make_provider() if left else object()
        results = {}
        for row in rows:
            result, paid = run_assignment(
                row,
                directory / row["case"] / row["arm"],
                provider,
                libraries[row["cutoff"]],
            )
            results[row["case"] + "/" + row["arm"]] = {
                "state": result["state"],
                "cost_usd": str(paid),
            }
        return results
