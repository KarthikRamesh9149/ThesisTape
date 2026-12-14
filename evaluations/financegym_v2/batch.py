"""Prepare, resume and export the official 400-question V2 run. Only funded-run can dispatch."""

import argparse
import json
import math
import tempfile
from dataclasses import dataclass
from decimal import Decimal, DecimalException, Inexact, localcontext
from pathlib import Path

from pydantic import ValidationError

from evaluations.financegym import runner
from scripts.disney_hulu_case import CaseError, read_saved_file
from scripts.research_team import check_configuration, new_record
from scripts.run_checkpoint import own_run, pause_on_signal, publish
from scripts.sol_baseline import json_bytes
from scripts.sol_provider import BudgetExhausted

from . import (
    astra_spend,
    batch_recovery,
    checkpoint,
    fresh_spend,
    pilot,
    preparation_spend,
    screen_spend,
)
from .__main__ import offline
from .dispatch_trace import Meter
from .evidence import ROOT, digest
from .web_session import WebSession
from .workflow import ARMS, ModelContractError, Task, first_request, release, research

RUN = ROOT.parents[1] / "runs/financegym-v2/final-400"
# Independent of the development ledger. This ceiling is not launch approval.
BENCHMARK_LIMIT = Decimal(100)


def benchmark_budget(plan, approved):
    """Enforce the total on the original registration, including partial restarts."""
    amount = Decimal(plan["maximum_usd"])
    if (
        not amount.is_finite()
        or not Decimal(0) < amount <= BENCHMARK_LIMIT
        or not approved.is_finite()
        or approved < 0
    ):
        raise ValueError("Benchmark funding exceeds the USD 100 ceiling or is invalid")
    return min(approved, BENCHMARK_LIMIT)


def prepare(
    questions,
    arm,
    case_cap,
    *,
    pool_usd=None,
    unstarted_floor_usd=None,
    recover_withheld=False,
):
    originals = runner.tasks(questions)
    if arm not in ARMS or not case_cap.is_finite() or case_cap <= 0:
        raise ValueError(
            "Choose a supported research arm and a positive per-question limit"
        )
    cap = case_cap.normalize()
    source_files = [
        *sorted(ROOT.glob("*.py")),
        Path(runner.__file__),
        ROOT.parent / "financegym/spend.py",
    ]
    plan = {
        "dataset_sha256": runner.PUBLIC["sha256"],
        "workflow_sha256": pilot.registration(),
        "batch_files_sha256": {
            p.relative_to(ROOT.parents[1]).as_posix(): digest(p.read_bytes())
            for p in source_files
        },
        "arm": arm,
        "source_mode": "public-web",
        "case_cap_usd": format(cap, "f"),
        "maximum_usd": format(cap * len(originals), "f"),
    }
    if pool_usd is not None or unstarted_floor_usd is not None:
        if not all(
            isinstance(v, Decimal) and v.is_finite() and v > 0
            for v in (pool_usd, unstarted_floor_usd)
        ):
            raise ValueError(
                "Pooled mode requires positive, finite pool and unstarted floor amounts"
            )
        try:
            with localcontext() as ctx:
                ctx.traps[Inexact] = True
                ceiling = case_cap.normalize()
                total = pool_usd.normalize()
                floor = unstarted_floor_usd.normalize()
                if not floor * len(originals) <= total <= ceiling * len(originals):
                    raise ValueError(
                        "The pool must cover all question floors and cannot exceed all question ceilings"
                    )
                plan.update(
                    budget_policy="sequential-pool-v1",
                    maximum_usd=format(total, "f"),
                    unstarted_floor_usd=format(floor, "f"),
                )
        except DecimalException as exc:
            raise ValueError(
                "Pooled USD amounts cannot be represented exactly"
            ) from exc
    if recover_withheld:
        plan["recovery_policy"] = batch_recovery.POLICY
    tickets = []
    for row in originals:
        task = Task(row["question"], row["cutoff"])
        tickets.append(
            {
                "case": row["task_id"],
                "arm": arm,
                "question": task.question,
                "cutoff": task.cutoff,
                **(
                    {"maximum_case_usd": plan["case_cap_usd"]}
                    if "budget_policy" in plan
                    else {"cap_usd": plan["case_cap_usd"]}
                ),
                "source_mode": "public-web",
                "first_request_sha256": digest(json_bytes(first_request(task, arm))),
            }
        )
    plan["assignments_sha256"] = digest(json_bytes(tickets))
    registration = digest(json_bytes(plan))
    return {
        **plan,
        "registration": registration,
        "assignments": [{**t, "registration": registration} for t in tickets],
    }


def allocated_ticket(plan, template, following, previous_settled):
    """Recompute the immutable ticket from the verified, finished prefix of this run."""
    if "budget_policy" not in plan:
        return template
    floor = Decimal(plan["unstarted_floor_usd"])
    try:
        with localcontext() as ctx:
            ctx.traps[Inexact] = True
            protected = following * floor
            cap = min(
                Decimal(template["maximum_case_usd"]),
                Decimal(plan["maximum_usd"]) - previous_settled - protected,
            )
    except DecimalException as exc:
        raise CaseError("The remaining pool cannot be allocated exactly") from exc
    if cap < floor:
        raise CaseError(
            "Prior charges leave insufficient funding for the registered floors"
        )
    return {
        **template,
        "cap_usd": format(cap.normalize(), "f"),
        "previous_settled_usd": format(previous_settled.normalize(), "f"),
        "unstarted_reserve_usd": format(protected.normalize(), "f"),
    }


class ExportSession(WebSession):
    """Count distinct editions actually consumed by the offline release replay."""

    def bind(self, record, save=None):
        self.editions = set()
        search = super().bind(record, save)

        def audit(jobs, cutoff):
            passages = search(jobs, cutoff)
            self.editions.update(p.edition for p in passages)
            return passages

        return audit


def _session(root, ticket, session_type=WebSession):
    task = Task(ticket["question"], ticket["cutoff"])
    return session_type(task, root / ticket["case"] / ("web-" + ticket["arm"]))


def _restore(root, ticket, session):
    """Verify the ticket, all saved charges and the exact decision before returning a usable memo."""
    folder = root / ticket["case"] / ticket["arm"]
    record = checkpoint.saved_record(folder, ticket)
    if record is None:
        return None, None
    check_configuration(record, checkpoint.configuration(ticket, session))
    meter = Meter(folder, record, None, continuing=True)
    result, _, error = checkpoint.inspect(meter)
    if error and result is None:
        result, _ = checkpoint.finish(meter, checkpoint.failed(session.task, error))
    rebuilt = checkpoint.replay(record, session, result)
    if result is None:
        if rebuilt is not None:
            result, _ = checkpoint.finish(meter, rebuilt)
        elif record.get("finishing") or (folder / "result.json").exists():
            raise CaseError("Incomplete release cannot be reconstructed")
    return meter, result


def _track_ids(meter, seen, previous=()):
    for stage, pair in meter.ids.items():
        if stage in previous:
            continue
        for kind in ("response_id", "request_id"):
            value = pair.get(kind)
            if not value:
                if kind == "response_id":
                    raise CaseError("Missing provider response identity")
                continue
            if (kind, value) in seen:
                raise CaseError(
                    "A provider receipt was reused across calls or assignments"
                )
            seen.add((kind, value))


def _generate(root, ticket, session, meter, provider, pause, started):
    folder = root / ticket["case"] / ticket["arm"]
    if meter is None:
        if folder.exists():
            folder.rmdir()
        record = new_record(
            checkpoint.configuration(ticket, session),
            folder,
            Decimal(ticket["cap_usd"]),
        )
        meter = Meter(folder, record, provider, pause=pause)
    else:
        meter.provider = provider
        meter.pause = pause
    if ticket["case"] not in started:
        started[ticket["case"]] = meter.record["checkpoint_id"]
        publish(root / "started.json", json_bytes(started))
    try:
        result = research(
            session.task,
            session.bind(meter.record, meter.save),
            meter,
            arm=ticket["arm"],
        )
    except (BudgetExhausted, ValidationError, ModelContractError) as error:
        result = checkpoint.failed(session.task, type(error).__name__)
    except CaseError:
        reason = checkpoint.billed_output_failure(folder, meter.record)
        if reason is None:
            raise
        result = checkpoint.failed(session.task, reason)
    result, _ = checkpoint.finish(meter, result)
    return result, meter


def _prior_exposure():
    """Reproduce the historical amounts, including the then-open reservations."""
    from evaluations.financegym.spend import report as historical

    from . import development_spend
    from .test_spend import report as pilots

    amounts = (
        historical(),
        pilots(require_terminal=True),
        preparation_spend.report(),
        development_spend.report(),
    )
    settled = sum(Decimal(row["settled_estimate_usd"]) for row in amounts)
    outstanding = sum(Decimal(row["outstanding_usd"]) for row in amounts)
    return settled, outstanding


def settled_history():
    """Balance immediately before the latest paired screen, after settlement."""
    settled, outstanding = _prior_exposure()
    record = preparation_spend.require_reconciled()
    if proof := record.get("settlement"):
        closed = Decimal(proof["legacy_reserved_usd"]) + Decimal(
            proof["preparation_reserved_usd"]
        )
        if outstanding != closed or Decimal(record["outstanding_usd"]):
            raise ValueError(
                "The current reservations differ from the verified settlement"
            )
        outstanding -= closed
    if outstanding:
        raise ValueError("New outstanding commitments must be reconciled first")
    return settled, outstanding


def comparison_opening():
    """Balance after the initial screen, before the subsequent comparisons."""
    settled, outstanding = settled_history()
    return screen_spend.reconcile(settled), outstanding


def current_exposure():
    """Include every later first attempt and recovery on official launch or resume."""
    settled, outstanding = comparison_opening()
    seen = set()
    total, retained = fresh_spend.reconcile(settled, RUN.parent, checked_ids=seen)
    total, later_hold = astra_spend.reconcile(total, RUN.parent, seen)
    return total, outstanding + retained + later_hold


def _registered(root, plan, *, create=False):
    path = root / "registration.json"
    if create:
        publish(path, json_bytes(plan))
    if read_saved_file(path) != json_bytes(plan):
        raise ValueError(
            "Existing batch was registered with a different dataset, cap, arm or workflow"
        )


def _check_started(started, row, meter):
    key = started.get(row["case"])
    if key is None:
        if meter is not None and meter.record["calls"]:
            raise CaseError(
                "A billed assignment has no corresponding batch journal entry"
            )
    elif meter is None or key != meter.record["checkpoint_id"]:
        raise CaseError(
            f"Restore the original checkpoint for {row['case']} before continuing"
        )


@dataclass
class CaseAttempts:
    primary: Meter | None
    primary_result: dict | None
    recovery: batch_recovery.Recovery | None = None

    @property
    def result(self):
        return self.recovery.result if self.recovery else self.primary_result

    def meters(self):
        if self.primary:
            yield "primary", self.primary
        if self.recovery and self.recovery.meter:
            yield "recovery", self.recovery.meter

    @property
    def spent(self):
        return sum((m.spent for _, m in self.meters()), Decimal(0))


def _inspect_recovery(root, row, session, case, started, enabled):
    case_dir = root / row["case"]
    if (
        enabled
        and case_dir.exists()
        and (
            case_dir.is_symlink()
            or {p.name for p in case_dir.iterdir()}
            - {row["arm"], "web-" + row["arm"], "recovery"}
        )
    ):
        raise CaseError("Unexpected attempt or file in registered case directory")
    area = case_dir / "recovery"
    key = row["case"] + "/recovery"
    if (
        area.is_symlink()
        or area.exists()
        and {p.name for p in area.iterdir()} - {row["arm"]}
    ):
        raise CaseError("Unregistered recovery attempt on disk")
    if enabled and case.primary_result and case.primary_result["state"] == "withheld":
        case.recovery = batch_recovery.inspect_job(
            area / row["arm"],
            row,
            session,
            case.primary,
            case.primary_result,
            started.get(key),
        )
    elif area.exists() or key in started:
        raise CaseError("Recovery has no eligible verified primary")


def _restore_case(root, row, session, started, enabled):
    meter, result = _restore(root, row, session)
    _check_started(started, row, meter)
    if result is None and meter is not None and meter.spent == Decimal(row["cap_usd"]):
        result, _ = checkpoint.finish(
            meter, checkpoint.failed(session.task, "BudgetExhausted")
        )
    case = CaseAttempts(meter, result)
    _inspect_recovery(root, row, session, case, started, enabled)
    if case.spent > Decimal(row["cap_usd"]):
        raise CaseError("Combined verified charges exceed the registered case ceiling")
    return case


def _validate_journal(started, tickets, enabled):
    allowed = {row["case"] for row in tickets}
    if enabled:
        allowed |= {k + "/recovery" for k in allowed}
    if (
        not isinstance(started, dict)
        or set(started) - allowed
        or not all(isinstance(v, str) and v for v in started.values())
    ):
        raise CaseError("Unregistered checkpoint in the batch journal")


def funded_run(
    questions,
    arm,
    case_cap,
    expected,
    project_cap,
    credits,
    authorized,
    make_provider,
    *,
    root=RUN,
    prior_exposure=_prior_exposure,
    pool_usd=None,
    unstarted_floor_usd=None,
    recover_withheld=False,
):
    from .test_spend import project_guard

    plan = prepare(
        questions,
        arm,
        case_cap,
        pool_usd=pool_usd,
        unstarted_floor_usd=unstarted_floor_usd,
        recover_withheld=recover_withheld,
    )
    if plan["registration"] != expected:
        raise ValueError(
            "Review the registration produced by prepare for this candidate"
        )
    if (
        make_provider is not None
        and len(plan["assignments"]) == 400
        and root.resolve() != RUN.resolve()
    ):
        raise ValueError(
            "A full benchmark requires the single registered run directory"
        )
    if root.resolve() == RUN.resolve() or len(plan["assignments"]) == 400:
        authorized = benchmark_budget(plan, authorized)
    root.mkdir(parents=True, exist_ok=True)
    with project_guard(root.parent), own_run(root):
        tickets = plan["assignments"]
        existing = (root / "registration.json").exists()
        if existing:
            _registered(root, plan)
        elif {p.name for p in root.iterdir()} - {
            ".writer.sqlite3",
            ".writer.sqlite3-journal",
            ".writer.sqlite3-shm",
            ".writer.sqlite3-wal",
        }:
            raise ValueError("Existing run has no registration")
        journal = root / "started.json"
        started = json.loads(read_saved_file(journal)) if journal.exists() else {}
        _validate_journal(started, tickets, recover_withheld)
        remaining, spent, ids, unfinished = Decimal(0), Decimal(0), set(), []
        known_prefix = Decimal(0)
        for index, template in enumerate(tickets):
            following = len(tickets) - index - 1
            row = allocated_ticket(plan, template, following, known_prefix)
            if (
                pool_usd is not None
                and unfinished
                and (
                    row["case"] in started
                    or (root / row["case"] / arm / "run.json").exists()
                )
            ):
                raise CaseError(
                    "A pooled checkpoint is missing a completed predecessor"
                )
            session = _session(root, row)
            case = _restore_case(root, row, session, started, recover_withheld)
            for _, meter in case.meters():
                _track_ids(meter, ids)
            spent += case.spent
            if case.result is None:
                remaining += case_cap - case.spent
                unfinished.append((template, following, session, case))
            elif case.result["state"] not in {"complete", "qualified"}:
                raise CaseError(
                    f"Batch stopped at {row['case']}: {case.result['state']}"
                )
            else:
                known_prefix += case.spent
        if not unfinished:
            return {"released": len(tickets), "settled_usd": str(spent)}
        if pool_usd is not None:
            remaining = min(pool_usd - spent, remaining)
        contingency = (
            max(pilot.RESERVE, Decimal(12)) if arm == "adaptive" else pilot.RESERVE
        )
        if root.resolve() == RUN.resolve():
            if prior_exposure is not _prior_exposure:
                raise ValueError("Official run requires verified project accounting")
            settled, outstanding = current_exposure()
            # Both verified service interruptions stay reserved in the project
            # and credit checks. An unknown or partial balance cannot be spent.
            if outstanding != fresh_spend.RETAINED + astra_spend.FAILED.maximum:
                raise ValueError("Unexpected outstanding development commitments")
            project_cap = min(project_cap, screen_spend.PROJECT_LIMIT)
            contingency = max(contingency, screen_spend.CONTINGENCY)
        else:
            settled, outstanding = prior_exposure()
        usable_credits = credits - contingency - outstanding
        if (
            not usable_credits.is_finite()
            or usable_credits < 0
            or not pilot.fundable(
                project_limit=project_cap,
                prior_settled=settled + spent,
                outstanding=outstanding,
                other_allocations=contingency,
                credits_available=usable_credits,
                approved=authorized - spent,
                requested=remaining,
            )
        ):
            raise ValueError(
                "Insufficient confirmed funding for every remaining assignment"
            )
        if make_provider is None:
            return {"fundable": True, "remaining_usd": str(remaining)}
        if not existing:
            _registered(root, plan, create=True)
        provider = make_provider()
        with pause_on_signal() as pause:
            for template, following, session, case in unfinished:
                row = allocated_ticket(plan, template, following, known_prefix)
                before = case.spent
                if case.primary_result is None:
                    previous = set(case.primary.ids) if case.primary else set()
                    case.primary_result, case.primary = _generate(
                        root, row, session, case.primary, provider, pause, started
                    )
                    _track_ids(case.primary, ids, previous)
                    if case.primary_result["state"] == "withheld" and recover_withheld:
                        _inspect_recovery(root, row, session, case, started, True)
                if case.recovery and case.recovery.result is None:
                    child = case.recovery
                    previous = set(child.meter.ids) if child.meter else set()
                    batch_recovery.generate(
                        child,
                        provider,
                        pause,
                        journal,
                        started,
                        row["case"] + "/recovery",
                    )
                    _track_ids(child.meter, ids, previous)
                spent += case.spent - before
                known_prefix += case.spent
                if case.spent > Decimal(row["cap_usd"]) or spent > Decimal(
                    plan["maximum_usd"]
                ):
                    raise CaseError(
                        "Verified provider spend exceeds the registered allocation"
                    )
                if case.result["state"] not in {"complete", "qualified"}:
                    raise CaseError(
                        f"Generation stopped at {row['case']}: {case.result['state']}. See its saved result and receipts."
                    )
        return {"released": len(tickets), "settled_usd": str(spent)}


def validate_file(questions, answers):
    """Keep reviewed CommonMark link destinations intact in the FinanceGym JSONL."""
    originals = runner.tasks(questions)
    raw = read_saved_file(answers)
    lines = raw.splitlines()
    if len(lines) != 400 or len(originals) != 400:
        raise CaseError("A full submission requires exactly 400 reports")
    from .research_policy import cited_report

    def unique(pairs):
        result = dict(pairs)
        if len(pairs) != len(result):
            raise CaseError("Duplicate report field")
        return result

    for row, line in zip(originals, lines, strict=True):
        try:
            answer = json.loads(line.decode("utf-8"), object_pairs_hook=unique)
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise CaseError("Malformed report JSON") from exc
        if not isinstance(answer, dict):
            raise CaseError("Expected a report object")
        if (
            set(answer)
            != {"question", "cutoff", "report", "num_docs_retrieved", "elapsed_s"}
            or answer["question"] != row["question"]
            or answer["cutoff"] != row["cutoff"]
            or not isinstance(answer["report"], str)
            or not cited_report(answer["report"])
            or type(answer["num_docs_retrieved"]) is not int
            or answer["num_docs_retrieved"] < 1
            or type(answer["elapsed_s"]) not in (int, float)
            or answer["elapsed_s"] > 2**53
            or not math.isfinite(answer["elapsed_s"])
            or answer["elapsed_s"] < 0
        ):
            raise CaseError(f"Invalid full-run report for {row['task_id']}")
    return {
        "rows": len(lines),
        "shares_original_order": True,
        "answers_sha256": digest(raw),
    }


def export(
    questions,
    arm,
    case_cap,
    dest,
    *,
    root=RUN,
    pool_usd=None,
    unstarted_floor_usd=None,
    recover_withheld=False,
):
    """Publish both files atomically after offline prompt, evidence and cost replay on all 400."""
    plan = prepare(
        questions,
        arm,
        case_cap,
        pool_usd=pool_usd,
        unstarted_floor_usd=unstarted_floor_usd,
        recover_withheld=recover_withheld,
    )
    if not root.is_dir():
        raise ValueError("No batch checkpoints to export")
    with own_run(root):
        _registered(root, plan)
        started = json.loads(read_saved_file(root / "started.json"))
        _validate_journal(started, plan["assignments"], recover_withheld)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            area = Path(tmp) / "verified"
            area.mkdir()
            audits, seen, total = [], set(), Decimal(0)
            with (area / "answers.jsonl").open("xb") as stream:
                for index, template in enumerate(plan["assignments"]):
                    row = allocated_ticket(
                        plan, template, len(plan["assignments"]) - index - 1, total
                    )
                    session = _session(root, row, ExportSession)
                    case = _restore_case(root, row, session, started, recover_withheld)
                    result = case.result
                    if case.primary is None or result is None:
                        raise CaseError(f"Incomplete batch assignment: {row['case']}")
                    memo = release(result)
                    attempts = []
                    for label, meter in case.meters():
                        if not meter.ids:
                            raise CaseError(
                                "A full-run report requires verified provider receipts"
                            )
                        _track_ids(meter, seen)
                        attempts.append(
                            {
                                "attempt": label,
                                "state": meter.record["state"],
                                "checkpoint_id": meter.record["checkpoint_id"],
                                "result_sha256": meter.record["result_sha256"],
                                "estimated_cost_usd": str(meter.spent),
                                "provider_generations": len(meter.ids),
                            }
                        )
                    documents = len(session.editions)
                    if not documents:
                        raise CaseError("Report has no verified dated search results")
                    answer = {
                        "question": row["question"],
                        "cutoff": row["cutoff"],
                        "report": memo,
                        "num_docs_retrieved": documents,
                        "elapsed_s": sum(
                            m.record["elapsed_ms"] for _, m in case.meters()
                        )
                        / 1000,
                    }
                    stream.write(
                        (json.dumps(answer, ensure_ascii=False) + "\n").encode()
                    )
                    total += case.spent
                    audits.append(
                        {
                            "task_id": row["case"],
                            **(
                                {
                                    k: row[k]
                                    for k in (
                                        "cap_usd",
                                        "previous_settled_usd",
                                        "unstarted_reserve_usd",
                                    )
                                }
                                if pool_usd is not None
                                else {}
                            ),
                            "state": result["state"],
                            "report_sha256": digest(memo.encode()),
                            "estimated_cost_usd": str(case.spent),
                            "provider_generations": sum(
                                a["provider_generations"] for a in attempts
                            ),
                            **(
                                {
                                    "attempts": attempts,
                                    "selected_attempt": attempts[-1]["attempt"],
                                }
                                if recover_withheld
                                else {}
                            ),
                        }
                    )
            summary = {
                **validate_file(questions, area / "answers.jsonl"),
                "registration": plan["registration"],
                "estimated_cost_usd": str(total),
                "provider_generations": sum(r["provider_generations"] for r in audits),
            }
            (area / "audit.json").write_bytes(
                json_bytes({**summary, "assignments": audits})
            )
            if dest.exists():
                if (
                    dest.is_symlink()
                    or not dest.is_dir()
                    or {p.name for p in dest.iterdir()}
                    != {"answers.jsonl", "audit.json"}
                    or any(
                        read_saved_file(dest / n) != (area / n).read_bytes()
                        for n in ("answers.jsonl", "audit.json")
                    )
                ):
                    raise CaseError("Destination contains a different export")
            else:
                area.rename(dest)
            return summary


def replay_pilot_budget(
    questions,
    arm,
    case_cap,
    *,
    pool_usd=None,
    unstarted_floor_usd=None,
    verify_receipts=False,
):
    """Apply the registered allocation policy to recorded fixed-source requests and settlements."""
    plan = prepare(
        questions,
        arm,
        case_cap,
        pool_usd=pool_usd,
        unstarted_floor_usd=unstarted_floor_usd,
    )
    published = json.loads(read_saved_file(ROOT / "research/primary-pilot-cost.json"))
    if verify_receipts:
        from .evaluator.pilot_cost import audit

        if published != audit():
            raise CaseError("Saved pilot receipts differ from the published cost audit")
    cases = [row for row in published["assignments"] if row["arm"] == arm]
    if len(cases) != 4 or len({row["case"] for row in cases}) != 4:
        raise CaseError("Expected the four primary pilot sequences")
    prefix, results = Decimal(0), []
    for index, row in enumerate(cases):
        following = len(plan["assignments"]) - index - 1
        feasible_prefix = (
            pool_usd is None
            or prefix + (following + 1) * unstarted_floor_usd <= pool_usd
        )
        cap = None
        if feasible_prefix:
            ticket = allocated_ticket(
                plan, plan["assignments"][index], following, prefix
            )
            cap = Decimal(ticket["cap_usd"])
        results.append(
            {
                "case": row["case"],
                "observed_state": row["state"],
                "effective_cap_usd": str(cap) if cap is not None else None,
                "settled_before_usd": str(prefix),
                "peak_stage": row["peak_stage"],
                "peak_required_usd": row["peak_required_usd"],
                "observed_spend_usd": row["settled_usd"],
                "recorded_sequence_fits": cap is not None
                and Decimal(row["peak_required_usd"]) <= cap,
            }
        )
        prefix += Decimal(row["settled_usd"])
    return {
        "basis": "Four historical fixed-source cases, placed first in a 400-question budget. Each case uses preceding observed settlements even if an earlier report was withheld. Actual research stops at the first withheld or failed report. A smaller token allowance can change an answer.",
        "source": "verified private receipts"
        if verify_receipts
        else "published verified pilot cost audit",
        "recorded_sequences_that_fit": sum(
            r["recorded_sequence_fits"] for r in results
        ),
        "observed_released_reports": sum(
            r["observed_state"] in {"complete", "qualified"} for r in results
        ),
        "observed_settled_usd": str(prefix),
        "cases": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parsers = parser.add_subparsers(dest="action", required=True)
    prep = parsers.add_parser("prepare")
    prep.add_argument("--output", type=Path)
    launch = parsers.add_parser("funded-run")
    for name in ("confirmed-project-cap", "confirmed-credits", "authorized-run-usd"):
        launch.add_argument("--" + name, type=Decimal, required=True)
    launch.add_argument("--registration", required=True)
    dump = parsers.add_parser("export")
    dump.add_argument("--destination", type=Path, required=True)
    replay = parsers.add_parser(
        "replay-pilot-budget",
        help="compare the old pilot reservations with the final allocation",
    )
    replay.add_argument("--verify-receipts", action="store_true")
    for p in [prep, launch, dump, replay]:
        p.add_argument("questions", type=Path)
        p.add_argument("--arm", choices=ARMS, required=True)
        p.add_argument(
            "--per-question-usd",
            type=Decimal,
            required=True,
            help="hard ceiling on one active question",
        )
        p.add_argument(
            "--pool-usd",
            type=Decimal,
            help="hard total generation cap; requires --unstarted-floor-usd",
        )
        p.add_argument(
            "--unstarted-floor-usd",
            type=Decimal,
            help="funding protected for every later question; requires --pool-usd",
        )
    for p in (prep, launch, dump):
        p.add_argument(
            "--recover-withheld",
            action="store_true",
            help="register one independently reviewed recovery within the same ticket budget",
        )
    verify = parsers.add_parser(
        "validate", help="check FinanceGym JSONL format and exact public question order"
    )
    verify.add_argument("questions", type=Path)
    verify.add_argument("answers", type=Path)
    a = parser.parse_args()
    if a.action != "funded-run":
        offline()
    pooled = (
        {"pool_usd": a.pool_usd, "unstarted_floor_usd": a.unstarted_floor_usd}
        if a.action != "validate"
        else {}
    )
    if a.action in {"prepare", "funded-run", "export"}:
        pooled["recover_withheld"] = a.recover_withheld
    if a.action == "prepare":
        plan = prepare(a.questions, a.arm, a.per_question_usd, **pooled)
        if a.output:
            a.output.parent.mkdir(parents=True, exist_ok=True)
            publish(a.output, json_bytes(plan))
        result = {k: v for k, v in plan.items() if k != "assignments"} | {
            "assignments": len(plan["assignments"])
        }
    elif a.action == "replay-pilot-budget":
        result = replay_pilot_budget(
            a.questions,
            a.arm,
            a.per_question_usd,
            **pooled,
            verify_receipts=a.verify_receipts,
        )
    elif a.action == "validate":
        result = validate_file(a.questions, a.answers)
    elif a.action == "export":
        result = export(a.questions, a.arm, a.per_question_usd, a.destination, **pooled)
    else:
        from scripts.sol_provider import project_key

        from .dispatch_trace import MeteredResponses

        result = funded_run(
            a.questions,
            a.arm,
            a.per_question_usd,
            a.registration,
            a.confirmed_project_cap,
            a.confirmed_credits,
            a.authorized_run_usd,
            lambda: MeteredResponses(project_key(ROOT.parents[1] / ".env.local")),
            **pooled,
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
