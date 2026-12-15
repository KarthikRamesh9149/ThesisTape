"""Prepare paired assignments offline. No credential loading or provider default in this module."""

import json
import random
from decimal import Decimal
from importlib.metadata import version
from pathlib import Path
from statistics import mean

from pydantic import ValidationError

from scripts.disney_hulu_case import CaseError
from scripts.research_team import check_configuration, new_record
from scripts.run_checkpoint import own_run
from scripts.sol_baseline import json_bytes
from scripts.sol_provider import BudgetExhausted

from . import checkpoint
from .checkpoint import failed, finish
from .dispatch_trace import Meter
from .evidence import CACHE, ROOT, digest, local_passages
from .model_meter import MODEL_RATES
from .web_session import WebSession
from .workflow import ModelContractError, Task, first_request, research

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
            "model_meter.py",
            "forecast_budget.py",
            "decision_leads.py",
            "batch.py",
            "batch_recovery.py",
            "change_binding.py",
            "question_horizon.py",
            "research_policy.py",
            "repair_focus.py",
            "financial_drivers.py",
            "preparation_spend.py",
            "provider_settlement.py",
            "screen_spend.py",
            "fresh_spend.py",
            "astra_spend.py",
            "comparison_spend.py",
            "development_spend.py",
            "quality_account.py",
            "table_claims.py",
            "citation_windows.py",
            "calculations.py",
            "holding_math.py",
            "labour_tables.py",
            "reported_changes.py",
            "operand_units.py",
            "coverage.py",
            "consequences.py",
            "__main__.py",
            "duty_schedule.py",
            "evidence.py",
            "filing_pages.py",
            "filing_quarters.py",
            "filing_narrative.py",
            "filing_context.py",
            "dependencies.py",
            "assurance.py",
            "release_tables.py",
            "prompt_packet.py",
            "review_budget.py",
            "dispatch_trace.py",
            "test_spend.py",
            "federal_register.py",
            "trade_fact_sheets.py",
            "cma_documents.py",
            "forecasting.py",
            "policy_documents.py",
            "publisher_search.py",
            "statcan_accounts.py",
            "issuer_releases.py",
            "issuer_events.py",
            "statcan_cpi.py",
            "stats_nz.py",
            "ownership.py",
            "tenders.py",
            "web_session.py",
            "gateway.py",
            "pilot.py",
            "checkpoint.py",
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
            "outcomes.json",
            "grading-guide.md",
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


def schedule(source_mode="registered"):
    if source_mode not in {"registered", "public-web"}:
        raise ValueError("Unknown pilot evidence mode")
    tasks = json.loads((ROOT / "pilot-cases.json").read_bytes())
    reg = registration()
    if source_mode == "public-web":
        reg = digest(json_bytes({"registration": reg, "source_mode": source_mode}))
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
                    **(
                        {"source_mode": source_mode}
                        if source_mode == "public-web"
                        else {}
                    ),
                    "first_request_sha256": digest(json_bytes(prompt)),
                }
            )
    if len(rows) != 8 or len({(r["case"], r["arm"]) for r in rows}) != 8:
        raise ValueError("Invalid paired registrations")
    return rows


def prepare(source_mode="registered"):
    rows = schedule(source_mode)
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
    directory = Path(directory)
    directory.parent.parent.mkdir(parents=True, exist_ok=True)
    with own_run(directory.parent.parent):
        return _run_assignment(row, directory, provider, corpus)


def _run_assignment(row, directory, provider, corpus):
    if provider is None or row not in schedule(row.get("source_mode", "registered")):
        raise ValueError("An explicit provider and registered assignment are required")
    directory = Path(directory)
    task = Task(row["question"], row["cutoff"])
    candidates = corpus if isinstance(corpus, WebSession) else tuple(corpus)
    cfg = checkpoint.configuration(row, candidates)
    # A canonical per-arm path and exclusive lock prevent duplicated dispatch on resume.
    if directory.name != row["arm"] or directory.parent.name != row["case"]:
        raise ValueError("Unexpected pilot assignment path")
    directory.parent.mkdir(parents=True, exist_ok=True)
    with own_run(directory.parent):
        record = checkpoint.saved_record(directory, row)
        if record is not None:
            check_configuration(record, cfg)
            meter = Meter(directory, record, provider, continuing=True)
            result, paid, error = checkpoint.inspect(meter)
            if result is not None:
                checkpoint.replay(record, candidates, result)
                return result, paid
            if error:
                return finish(meter, failed(task, error))
            if record.get("finishing") is not None:
                rebuilt = checkpoint.replay(record, candidates, None)
                if rebuilt is None:
                    raise CaseError(
                        "Release decision cannot be reconstructed from receipts"
                    )
                return finish(meter, rebuilt)
        else:
            # An empty directory can be left between mkdir and the initial checkpoint.
            if directory.exists():
                directory.rmdir()
            meter = Meter(directory, new_record(cfg, directory, PER_ARM), provider)

        def search(jobs, cutoff):
            return candidates

        discover = (
            candidates.bind(meter.record, meter.save)
            if isinstance(candidates, WebSession)
            else search
        )
        try:
            result = research(task, discover, meter, arm=row["arm"])
        except (BudgetExhausted, ValidationError, ModelContractError) as error:
            result = failed(task, type(error).__name__)
        except CaseError:
            reason = checkpoint.billed_output_failure(directory, meter.record)
            if reason is None:
                raise
            result = failed(task, reason)
        return finish(meter, result)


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
    team = [r for r in rows if r["arm"] == "team"]
    pre, post = (mean(r[k] for r in team) for k in ("pre", "post"))
    return {
        "events": len(diffs),
        "pre_paired_difference": mean(x for x, _ in diffs),
        "post_paired_difference": mean(y for _, y in diffs),
        "pre_interval": interval_pre,
        "post_interval": interval_post,
        "mean_team_usd": str(sum(cost) / len(cost)),
        "team_pre": pre,
        "team_post": post,
        "extrapolated_400_usd": str(400 * sum(cost) / len(cost)),
        "enough_for_broader_trial": all(r["status"] == "complete" for r in rows)
        and len(expected_ids) >= 4
        and pre >= 0.68
        and post >= 0.22
        and mean(x for x, _ in diffs) >= 0
        and sum(y > 0 for _, y in diffs) * 2 >= len(expected_ids)
        and mean(y for _, y in diffs) > 0,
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
    source_mode="registered",
):
    """Fund just the four registered pairs. Reconcile earlier assignments before any new dispatch."""
    from evaluations.financegym.spend import report

    rows = schedule(source_mode)
    if expected_registration != rows[0]["registration"]:
        raise ValueError("Pilot code, inputs or registration changed since preparation")
    directory.mkdir(exist_ok=True, parents=True)
    with own_run(directory):
        earlier = (accounting or report)()
        spent = Decimal(0)
        left = Decimal(0)
        existing, results = {}, {}
        for row in rows:
            folder = directory / row["case"] / row["arm"]
            key = row["case"] + "/" + row["arm"]
            record = checkpoint.saved_record(folder, row)
            if record is None:
                left += PER_ARM
                continue
            with own_run(folder.parent):
                meter = Meter(folder, record, None, continuing=True)
                result, paid, error = checkpoint.inspect(meter)
                if result is None and error:
                    result, paid = finish(
                        meter, failed(Task(row["question"], row["cutoff"]), error)
                    )
            existing[key] = record, result
            spent += paid
            if result is None:
                left += PER_ARM - paid
            else:
                results[key] = {"state": result["state"], "cost_usd": str(paid)}

        def check_funding():
            from . import test_spend

            other_tests = Decimal(0)
            if left and directory == test_spend.RUNS / "paired":
                # All funded V2 entry points take this primary directory's lock.
                other_tests = test_spend.check_commitment("paired", left)
            if left and not fundable(
                project_limit=project_cap,
                prior_settled=Decimal(earlier["settled_estimate_usd"])
                + spent
                + other_tests,
                outstanding=Decimal(earlier["outstanding_usd"]),
                other_allocations=Decimal(1),
                credits_available=credits,
                approved=authorized - spent,
                requested=left,
            ):
                raise ValueError(
                    "Remaining registered assignments exceed confirmed funding"
                )

        if not existing:
            check_funding()
        fixed = (
            {
                cutoff: tuple(local_passages(cutoff, cache))
                for cutoff in sorted({r["cutoff"] for r in rows})
            }
            if source_mode == "registered"
            else {}
        )
        libraries = {}
        for row in rows:
            key = row["case"] + "/" + row["arm"]
            library = (
                WebSession(
                    Task(row["question"], row["cutoff"]),
                    directory / row["case"] / ("web-" + row["arm"]),
                )
                if source_mode == "public-web"
                else fixed[row["cutoff"]]
            )
            libraries[key] = library
            cfg = checkpoint.configuration(row, library)
            if key in existing:
                record, result = existing[key]
                check_configuration(record, cfg)
                rebuilt = checkpoint.replay(record, library, result)
                if result is None:
                    folder = directory / row["case"] / row["arm"]
                    meter = Meter(folder, record, None, continuing=True)
                    available = PER_ARM - meter.spent
                    sidecar = folder / "result.json"
                    if (
                        sidecar.exists() or record.get("finishing") is not None
                    ) and rebuilt is None:
                        raise CaseError(
                            "Existing unsealed result has no verified terminal replay"
                        )
                    if rebuilt is None and available == 0:
                        rebuilt = failed(
                            Task(row["question"], row["cutoff"]), "BudgetExhausted"
                        )
                    if rebuilt is not None:
                        recovered, paid = finish(meter, rebuilt)
                        results[key] = {
                            "state": recovered["state"],
                            "cost_usd": str(paid),
                        }
                        left -= available
        if existing:
            check_funding()
        if len(results) == len(rows):
            return results
        provider = make_provider()
        for row in rows:
            key = row["case"] + "/" + row["arm"]
            if key in results:
                continue
            result, paid = _run_assignment(
                row,
                directory / row["case"] / row["arm"],
                provider,
                libraries[key],
            )
            results[key] = {
                "state": result["state"],
                "cost_usd": str(paid),
            }
        return results
