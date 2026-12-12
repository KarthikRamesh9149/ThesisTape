"""Diagnose the team on four registered questions with unseeded, cutoff-bound public search.

The fixed-source paired pilot measures synthesis given dated documents. This diagnostic also
measures discovery. Its team-only release and cost observations cannot isolate the effect of
orchestration or predict a FinanceGym grade.
"""

import argparse
import json
import re
from decimal import Decimal
from pathlib import Path

from evaluations.financegym.spend import report as historical
from scripts.disney_hulu_case import CaseError, read_saved_file
from scripts.research_desk_agent import Search
from scripts.research_team import new_record
from scripts.run_checkpoint import own_run, publish
from scripts.sol_baseline import json_bytes

from . import batch, checkpoint, pilot, test_spend
from .__main__ import offline
from .dispatch_trace import Meter
from .evidence import ROOT, digest

PER_CASE = Decimal("0.25")
TOTAL = Decimal(1)
FINAL_CASE_LIMIT = Decimal("0.15")
# The original public-web engine was paid at commit 5bf224f. Its pre-versioned directory
# has no engine digest in its name; this binding survives after private checkpoints are archived.
ORIGINAL_ENGINE = "1041efb63bedb256ac44f4c6b9dbf73ac07162007d10d9769809c8a1856bf5a5"


def prepare():
    rows = [row for row in pilot.schedule("public-web") if row["arm"] == "team"]
    if (
        len(rows) != 4
        or len({r["case"] for r in rows}) != 4
        or any(
            r["source_mode"] != "public-web" or Decimal(r["cap_usd"]) != PER_CASE
            for r in rows
        )
    ):
        raise ValueError(
            "The web diagnostic requires the four registered team assignments at USD 0.25 each"
        )
    files = [*sorted(ROOT.glob("*.py")), ROOT.parent / "financegym/spend.py"]
    plan = {
        "experiment": "registered-four-team-public-web-v1",
        "assignments": rows,
        "seeded_editions": 0,
        "case_limit_usd": str(PER_CASE),
        "maximum_usd": str(TOTAL),
        "stop_if_state": ["failed", "withheld"],
        "warn_if_case_spend_exceeds_usd": str(FINAL_CASE_LIMIT),
        "interpretation": "Team-only discovery and writing on four known questions. The fixed-source pairs measure writing given documents. Differences across source modes cannot isolate the benefit of orchestration.",
        "candidate_sha256": digest(
            json_bytes(
                {
                    p.relative_to(ROOT.parents[1]).as_posix(): digest(p.read_bytes())
                    for p in files
                }
            )
        ),
    }
    return {**plan, "registration": digest(json_bytes(plan))}


def tranche(plan, root, revised):
    """A public-web engine has just one billing location, independent of launcher-only changes."""
    engines = {r["registration"] for r in plan["assignments"]}
    if len(engines) != 1 or not re.fullmatch("[0-9a-f]{64}", engine := engines.pop()):
        raise CaseError("Inconsistent public-web engine registrations")
    if revised and engine == ORIGINAL_ENGINE:
        raise CaseError(
            "This engine already belongs to the original web-pilot registration"
        )
    if not revised and engine != ORIGINAL_ENGINE:
        raise CaseError(
            "Use --revised for this engine; the original web-pilot replays from commit 5bf224f"
        )
    return root / "nov26" / (f"web-{engine}-pilot" if revised else "web-pilot")


def _check_locations(plan, folder, root):
    # The project lock is held during this check. The cumulative ledger has already authenticated
    # every live receipt and rejects archived target rows whose original private files are absent.
    engine = plan["assignments"][0]["registration"]
    for other in [root / "paired", *sorted((root / "nov26").glob("*-pilot"))]:
        if other == folder:
            continue
        for path in other.glob("*/*/run.json"):
            ticket = json.loads(read_saved_file(path))["ticket"]
            if (
                ticket.get("source_mode") == "public-web"
                and ticket["arm"] == "team"
                and ticket["registration"] == engine
            ):
                raise CaseError(
                    f"This public-web engine already has a checkpoint under {other.name}"
                )


def _registration(folder, plan):
    registered = folder / "registration.json"
    expected = {folder / r["case"] / "team" for r in plan["assignments"]}
    actual = {p.parent for p in folder.glob("*/*/run.json")}
    if actual - expected:
        raise CaseError("Unregistered assignment in the web diagnostic directory")
    if registered.exists():
        if read_saved_file(registered) != json_bytes(plan):
            raise CaseError("Web diagnostic was prepared with a different candidate")
    elif actual or (folder / "started.json").exists():
        raise CaseError("Restore the original web diagnostic registration")


def _failed_editions(meter, session):
    # Failed generations have no final memo to replay. Verify their earlier source receipts directly.
    search = session.bind(meter.record)
    if session.directory.is_symlink() or session.directory.parent.is_symlink():
        raise CaseError("Invalid diagnostic source directory")
    for key in meter.record.get("web_receipts", {}):
        if not re.fullmatch("[0-9a-f]{64}", key):
            raise CaseError("Invalid web receipt identity")
        raw = read_saved_file(session.directory / (key + ".json"))
        request = json.loads(raw)["request"]
        if digest(json_bytes(request)) != key or request["policy"] != session.policy:
            raise CaseError("Changed recorded diagnostic search")
        search(
            [Search.model_validate(job) for job in request["jobs"]], request["max_date"]
        )


def _inspection(folder, plan, started):
    info, left = [], Decimal(0)
    for ticket in plan["assignments"]:
        session = batch._session(folder, ticket, batch.ExportSession)
        try:
            meter, result = batch._restore(folder, ticket, session)
            batch._check_started(started, ticket, meter)
        except (ValueError, OSError) as exc:
            raise CaseError(f"{ticket['case']}: {exc}") from exc
        paid = meter.spent if meter else Decimal(0)
        if result is None and paid == PER_CASE:
            result, _ = checkpoint.finish(
                meter, checkpoint.failed(session.task, "BudgetExhausted")
            )
        if result is None:
            left += PER_CASE - paid
        elif result["state"] == "failed":
            _failed_editions(meter, session)
        info.append(
            {
                "case": ticket["case"],
                "state": result["state"]
                if result
                else ("in_progress" if meter else "unattempted"),
                "estimated_cost_usd": str(paid),
                "provider_generations": len(meter.record["calls"]) if meter else 0,
                "web_search_receipts": len(meter.record.get("web_receipts", {}))
                if meter
                else 0,
                "retrieved_editions": len(getattr(session, "editions", set())),
            }
        )
    return info, left


def _summary(plan, rows):
    stop = next(
        (r["case"] for r in rows if r["state"] in {"failed", "withheld"}),
        None,
    )
    return {
        "registration": plan["registration"],
        "source_mode": "public-web",
        "interpretation": plan["interpretation"],
        "above_final_case_limit": [
            r["case"]
            for r in rows
            if Decimal(r["estimated_cost_usd"]) > FINAL_CASE_LIMIT
        ],
        "qualified": sum(r["state"] == "qualified" for r in rows),
        "enrolled": len(rows),
        "attempted": sum(r["state"] != "unattempted" for r in rows),
        "released": sum(r["state"] in {"complete", "qualified"} for r in rows),
        "estimated_cost_usd": str(sum(Decimal(r["estimated_cost_usd"]) for r in rows)),
        "stopped_on": stop,
        "assignments": rows,
    }


def _started(folder):
    path = folder / "started.json"
    return json.loads(read_saved_file(path)) if path.exists() else {}


def _admit(folder, ticket, session, started):
    """Persist a checkpoint identity before its first paid request."""
    case = ticket["case"]
    arm_dir = folder / case / "team"
    arm_dir.parent.mkdir(exist_ok=True)
    with own_run(arm_dir.parent):
        record = checkpoint.saved_record(arm_dir, ticket)
        if record is None:
            if arm_dir.exists():
                arm_dir.rmdir()
            record = new_record(
                checkpoint.configuration(ticket, session), arm_dir, PER_CASE
            )
            Meter(arm_dir, record, None)
        if case not in started:
            started[case] = record["checkpoint_id"]
            publish(folder / "started.json", json_bytes(started))


def status(*, root=test_spend.RUNS, archive=test_spend.ARCHIVE, revised=False):
    plan = prepare()
    folder = tranche(plan, root, revised)
    relative = folder.relative_to(root).as_posix() + "/"
    for key, row in test_spend._archived(archive).items():
        if row["path"].startswith(relative):
            path = root / row["path"] / "run.json"
            if (
                not path.is_file()
                or digest(json.loads(read_saved_file(path))["checkpoint_id"].encode())
                != key
            ):
                raise CaseError(
                    "Restore archived test checkpoints before reporting this tranche"
                )
    if not folder.exists():
        return _summary(plan, _inspection(folder, plan, {})[0])
    with own_run(folder):
        _registration(folder, plan)
        return _summary(plan, _inspection(folder, plan, _started(folder))[0])


def launch(
    expected,
    authorized,
    project_cap,
    credits,
    make_provider,
    *,
    root=test_spend.RUNS,
    archive=test_spend.ARCHIVE,
    revised=False,
):
    plan = prepare()
    if (
        expected != plan["registration"]
        or not authorized.is_finite()
        or not Decimal(0) < authorized <= TOTAL
    ):
        raise ValueError(
            "Incorrect candidate registration or diagnostic spending authorization"
        )
    folder = tranche(plan, root, revised)
    folder.mkdir(parents=True, exist_ok=True)
    with own_run(folder):
        _registration(folder, plan)
        started = _started(folder)
        rows, remaining = _inspection(folder, plan, started)
        summary = _summary(plan, rows)
        if summary["stopped_on"] or not remaining:
            test_spend.report(root, archive)
            return summary
        with test_spend.test_budget(
            remaining, tranche=folder, root=root, archive=archive
        ):
            _check_locations(plan, folder, root)
            previous = [historical(), test_spend.report(root, archive)]
            paid = sum(Decimal(r["settled_estimate_usd"]) for r in previous)
            outstanding = sum(Decimal(r["outstanding_usd"]) for r in previous)
            if not pilot.fundable(
                project_limit=project_cap,
                prior_settled=paid,
                outstanding=outstanding,
                other_allocations=Decimal(0),
                credits_available=credits - outstanding,
                approved=authorized - Decimal(summary["estimated_cost_usd"]),
                requested=remaining,
            ):
                raise ValueError(
                    "Unfinished web diagnostic assignments exceed the confirmed budget"
                )
            reg = folder / "registration.json"
            if not reg.exists():
                publish(reg, json_bytes(plan))
            provider = make_provider()
            for ticket, row in zip(plan["assignments"], rows, strict=True):
                if row["state"] in checkpoint.TERMINAL:
                    continue
                if prepare()["registration"] != expected:
                    raise CaseError("Candidate changed during the diagnostic")
                session = batch._session(folder, ticket)
                _admit(folder, ticket, session, started)
                pilot._run_assignment(
                    ticket, folder / ticket["case"] / "team", provider, session
                )
                # Recheck transcripts, actual admitted editions and cumulative provider identities.
                rows, _ = _inspection(folder, plan, started)
                test_spend.report(root, archive)
                summary = _summary(plan, rows)
                if summary["stopped_on"]:
                    break
            return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    prep = actions.add_parser("prepare")
    prep.add_argument("--output", type=Path)
    stat = actions.add_parser("status")
    run = actions.add_parser("run")
    for mode in (prep, stat, run):
        mode.add_argument(
            "--revised",
            action="store_true",
            help="use this revised engine’s unique, registration-bound tranche",
        )
    run.add_argument("--registration", required=True)
    for name in ["authorized-usd", "confirmed-project-cap", "confirmed-credits"]:
        run.add_argument("--" + name, required=True, type=Decimal)
    a = parser.parse_args()
    if a.action != "run":
        offline()
    if a.action == "prepare":
        result = prepare()
        folder = tranche(result, test_spend.RUNS, a.revised)
        if a.output:
            a.output.parent.mkdir(parents=True, exist_ok=True)
            publish(a.output, json_bytes(result))
        if a.revised:
            result = {
                **result,
                "tranche": folder.relative_to(test_spend.RUNS).as_posix(),
            }
    elif a.action == "status":
        result = status(revised=a.revised)
    else:
        from scripts.sol_provider import project_key

        from .dispatch_trace import MeteredResponses

        result = launch(
            a.registration,
            a.authorized_usd,
            a.confirmed_project_cap,
            a.confirmed_credits,
            lambda: MeteredResponses(project_key(ROOT.parents[1] / ".env.local")),
            revised=a.revised,
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
