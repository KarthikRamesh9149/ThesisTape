"""Prepare, resume and export the official 400-question V2 run. Only funded-run can dispatch."""

import argparse
import json
import math
import re
import tempfile
from decimal import Decimal
from pathlib import Path

from pydantic import ValidationError

from evaluations.financegym import runner
from scripts.disney_hulu_case import CaseError, read_saved_file
from scripts.research_team import check_configuration, new_record
from scripts.run_checkpoint import own_run, pause_on_signal, publish
from scripts.sol_baseline import json_bytes
from scripts.sol_provider import BudgetExhausted
from scripts.team_meter import Meter

from . import checkpoint, pilot
from .__main__ import offline
from .evidence import ROOT, digest
from .web_session import WebSession
from .workflow import ModelContractError, Task, first_request, release, research

RUN = ROOT.parents[1] / "runs/financegym-v2/final-400"


def prepare(questions, arm, case_cap):
    originals = runner.tasks(questions)
    if arm not in {"single", "team"} or not case_cap.is_finite() or case_cap <= 0:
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
    tickets = []
    for row in originals:
        task = Task(row["question"], row["cutoff"])
        tickets.append(
            {
                "case": row["task_id"],
                "arm": arm,
                "question": task.question,
                "cutoff": task.cutoff,
                "cap_usd": plan["case_cap_usd"],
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
    from evaluations.financegym.spend import report as historical

    from .test_spend import report as pilots

    amounts = (historical(), pilots(require_terminal=True))
    settled = sum(Decimal(row["settled_estimate_usd"]) for row in amounts)
    outstanding = sum(Decimal(row["outstanding_usd"]) for row in amounts)
    return settled, outstanding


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
):
    from .test_spend import project_guard

    plan = prepare(questions, arm, case_cap)
    if plan["registration"] != expected:
        raise ValueError(
            "Review the registration produced by prepare for this candidate"
        )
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
        remaining, spent, ids, unfinished = Decimal(0), Decimal(0), set(), []
        for row in tickets:
            session = _session(root, row)
            meter, result = _restore(root, row, session)
            _check_started(started, row, meter)
            if meter is not None:
                spent += meter.spent
                _track_ids(meter, ids)
            if result is None:
                remaining += Decimal(row["cap_usd"]) - (meter.spent if meter else 0)
                unfinished.append((row, session, meter))
            elif result["state"] not in {"complete", "qualified"}:
                raise CaseError(f"Batch stopped at {row['case']}: {result['state']}")
        if not unfinished:
            return {"released": len(tickets), "settled_usd": str(spent)}
        settled, outstanding = prior_exposure()
        usable_credits = credits - pilot.RESERVE - outstanding
        if (
            not usable_credits.is_finite()
            or usable_credits < 0
            or not pilot.fundable(
                project_limit=project_cap,
                prior_settled=settled + spent,
                outstanding=outstanding,
                other_allocations=pilot.RESERVE,
                credits_available=usable_credits,
                approved=authorized - spent,
                requested=remaining,
            )
        ):
            raise ValueError(
                "Insufficient confirmed funding for every remaining assignment"
            )
        if not existing:
            _registered(root, plan, create=True)
        provider = make_provider()
        with pause_on_signal() as pause:
            for row, session, meter in unfinished:
                previous = set(meter.ids) if meter else set()
                paid = meter.spent if meter else Decimal(0)
                result, meter = _generate(
                    root, row, session, meter, provider, pause, started
                )
                _track_ids(meter, ids, previous)
                spent += meter.spent - paid
                if result["state"] not in {"complete", "qualified"}:
                    raise CaseError(
                        f"Generation stopped at {row['case']}: {result['state']}. See its saved result and receipts."
                    )
        return {"released": len(tickets), "settled_usd": str(spent)}


def validate_file(questions, answers):
    """Keep reviewed CommonMark link destinations intact in the FinanceGym JSONL."""
    originals = runner.tasks(questions)
    raw = read_saved_file(answers)
    lines = raw.splitlines()
    if len(lines) != 400 or len(originals) != 400:
        raise CaseError("A full submission requires exactly 400 reports")
    citation = re.compile(r"\]\((?:<https://[^<>\s]+>|https://[^<>\s]+)\)")
    for row, line in zip(originals, lines, strict=True):
        answer = json.loads(line)
        if (
            set(answer)
            != {"question", "cutoff", "report", "num_docs_retrieved", "elapsed_s"}
            or answer["question"] != row["question"]
            or answer["cutoff"] != row["cutoff"]
            or not isinstance(answer["report"], str)
            or not citation.search(answer["report"])
            or type(answer["num_docs_retrieved"]) is not int
            or answer["num_docs_retrieved"] < 1
            or type(answer["elapsed_s"]) not in (int, float)
            or not math.isfinite(answer["elapsed_s"])
            or answer["elapsed_s"] < 0
        ):
            raise CaseError(f"Invalid full-run report for {row['task_id']}")
    return {
        "rows": len(lines),
        "shares_original_order": True,
        "answers_sha256": digest(raw),
    }


def export(questions, arm, case_cap, dest, *, root=RUN):
    """Publish both files atomically after offline prompt, evidence and cost replay on all 400."""
    plan = prepare(questions, arm, case_cap)
    if not root.is_dir():
        raise ValueError("No batch checkpoints to export")
    with own_run(root):
        _registered(root, plan)
        started = json.loads(read_saved_file(root / "started.json"))
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            area = Path(tmp) / "verified"
            area.mkdir()
            audits, seen, total = [], set(), Decimal(0)
            with (area / "answers.jsonl").open("xb") as stream:
                for row in plan["assignments"]:
                    session = _session(root, row, ExportSession)
                    meter, result = _restore(root, row, session)
                    _check_started(started, row, meter)
                    if meter is None or result is None:
                        raise CaseError(f"Incomplete batch assignment: {row['case']}")
                    memo = release(result)
                    if not meter.ids:
                        raise CaseError(
                            "A full-run report requires verified provider receipts"
                        )
                    _track_ids(meter, seen)
                    documents = len(session.editions)
                    if not documents:
                        raise CaseError("Report has no verified dated search results")
                    answer = {
                        "question": row["question"],
                        "cutoff": row["cutoff"],
                        "report": memo,
                        "num_docs_retrieved": documents,
                        "elapsed_s": meter.record["elapsed_ms"] / 1000,
                    }
                    stream.write(
                        (json.dumps(answer, ensure_ascii=False) + "\n").encode()
                    )
                    total += meter.spent
                    audits.append(
                        {
                            "task_id": row["case"],
                            "state": result["state"],
                            "report_sha256": digest(memo.encode()),
                            "estimated_cost_usd": str(meter.spent),
                            "provider_generations": len(meter.ids),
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
    for p in [prep, launch, dump]:
        p.add_argument("questions", type=Path)
        p.add_argument("--arm", choices=("single", "team"), required=True)
        p.add_argument("--per-question-usd", type=Decimal, required=True)
    verify = parsers.add_parser(
        "validate", help="check FinanceGym JSONL format and exact public question order"
    )
    verify.add_argument("questions", type=Path)
    verify.add_argument("answers", type=Path)
    a = parser.parse_args()
    if a.action != "funded-run":
        offline()
    if a.action == "prepare":
        plan = prepare(a.questions, a.arm, a.per_question_usd)
        if a.output:
            a.output.parent.mkdir(parents=True, exist_ok=True)
            publish(a.output, json_bytes(plan))
        result = {k: v for k, v in plan.items() if k != "assignments"} | {
            "assignments": len(plan["assignments"])
        }
    elif a.action == "validate":
        result = validate_file(a.questions, a.answers)
    elif a.action == "export":
        result = export(a.questions, a.arm, a.per_question_usd, a.destination)
    else:
        from scripts.sol_provider import OpenAIResponses, project_key

        result = funded_run(
            a.questions,
            a.arm,
            a.per_question_usd,
            a.registration,
            a.confirmed_project_cap,
            a.confirmed_credits,
            a.authorized_run_usd,
            lambda: OpenAIResponses(project_key(ROOT.parents[1] / ".env.local")),
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
