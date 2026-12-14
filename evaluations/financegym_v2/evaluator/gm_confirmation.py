"""One separately funded public-web confirmation on the original unattempted GM question."""

import argparse
import json
import os
from decimal import Decimal
from pathlib import Path

from evaluations.financegym.spend import report as historical_spend
from scripts.disney_hulu_case import CaseError, read_saved_file
from scripts.run_checkpoint import (
    load,
    own_run,
    pause_on_signal,
    publish,
    sync_directory,
)
from scripts.sol_baseline import json_bytes

from .. import batch, checkpoint, pilot, test_spend, web_pilot
from ..__main__ import offline
from ..evidence import ROOT, digest
from ..workflow import Task, first_request, release
from . import web_holdout_study as original

CASE = "gm-ev"
CAP = Decimal("0.25")
RUN_NAME = "gm-confirmation-pilot"
PROTOCOL = Path(__file__).with_name("gm_confirmation_protocol.json")


def prepare():
    protocol = load(PROTOCOL)
    if (
        digest(read_saved_file(original.DATA / "lock.json"))
        != protocol["original_lock_sha256"]
    ):
        raise CaseError("Original question, rubric and outcome commitments changed")
    cases = original.locked("questions.json")
    if [c["id"] for c in cases] != ["chip-tariff", CASE]:
        raise CaseError("Original two-question order changed")
    row = cases[1]
    task = Task(row["question"], row["cutoff"])
    engine = pilot.registration()
    ticket = {
        "case": CASE,
        "arm": "team",
        "source_mode": "public-web",
        "question": task.question,
        "cutoff": task.cutoff,
        "cap_usd": str(CAP),
        "first_request_sha256": digest(json_bytes(first_request(task, "team"))),
    }
    # The public rubric/outcome commitment is already pinned. Generation never opens their files.
    control_files = [
        Path(__file__),
        PROTOCOL,
        Path(__file__).with_name("gm_confirmation_grade.py"),
        Path(original.__file__),
        Path(__file__).with_name("web_holdout_grade.py"),
        Path(__file__).with_name("transfer_grade.py"),
        ROOT.parent / "financegym/spend.py",
        *sorted(ROOT.glob("*.py")),
    ]
    plan = {
        "experiment": "unattempted-gm-public-web-confirmation-v1",
        "engine_sha256": engine,
        "original_registration": protocol["original_registration"],
        "files_sha256": {
            p.relative_to(ROOT.parents[1]).as_posix(): digest(read_saved_file(p))
            for p in control_files
        },
        "ticket_sha256": digest(json_bytes(ticket)),
        "maximum_usd": str(CAP),
        "seeded_editions": 0,
        "interpretation": "One team report on the original GM question and cutoff. The preceding two-case study retains its original denominator and stop decision.",
    }
    reg = digest(json_bytes(plan))
    return {
        **plan,
        "registration": reg,
        "assignments": [{**ticket, "registration": reg}],
    }


def _witness(archive, supplied):
    if supplied is not None:
        return supplied
    if archive == test_spend.ARCHIVE:
        return Path(__file__).with_name("gm-confirmation-admission.json")
    return archive.with_name("gm-confirmation-admission.json")


def _history(root, archive, folder, plan):
    protocol = load(PROTOCOL)
    rows, live = test_spend._merged(root, archive)
    baseline = protocol["verified_prior_non_gm_checkpoints"]
    if any(
        key not in rows or digest(json_bytes(rows[key])) != sha
        for key, sha in baseline.items()
    ):
        raise CaseError("Restore the authenticated pre-confirmation charge history")
    chip = rows[protocol["chip_checkpoint_sha256"]]
    if (
        chip["path"] != "nov26/unseeded-pilot/chip-tariff/team"
        or chip["state"] != "withheld"
        or not chip["calls"]
    ):
        raise CaseError("Original chip stop has not been authenticated")
    prior_dir = root / "nov26" / original.RUN_NAME
    if prior_dir.exists() and any(prior_dir.iterdir()):
        if (
            digest(read_saved_file(prior_dir / "registration.json"))
            != protocol["original_plan_sha256"]
        ):
            raise CaseError("Restore the original stopped study registration")
        started = load(prior_dir / "started.json")
        if (
            set(started) != {"chip-tariff"}
            or digest(started["chip-tariff"].encode())
            != protocol["chip_checkpoint_sha256"]
        ):
            raise CaseError(
                "Original enrollment journal does not establish an unattempted GM assignment"
            )
    expected = (folder / CASE / "team").relative_to(root).as_posix()
    question = " ".join(plan["assignments"][0]["question"].casefold().split())
    # A started journal can outlive a deleted assignment before its first archive.
    for cohort in sorted((root / "nov26").glob("*-pilot")):
        if cohort == folder or not (cohort / "started.json").exists():
            continue
        journal = web_pilot._started(cohort)
        roster = load(cohort / "registration.json")["assignments"]
        if set(journal) - {t["case"] for t in roster}:
            raise CaseError("Restore the registered roster for another started study")
        if any(
            t["case"] in journal
            and (
                t["case"] == CASE
                or " ".join(t["question"].casefold().split()) == question
            )
            for t in roster
        ):
            raise CaseError("GM already appears in another study's started journal")
    for key, row in rows.items():
        if key in baseline:
            continue
        if row["path"] == expected:
            if key not in live:
                raise CaseError("Restore archived GM confirmation checkpoints")
            continue
        if key not in live:
            raise CaseError(
                "Restore unidentified archived checkpoints to exclude earlier GM calls"
            )
        ticket = load(root / row["path"] / "run.json")["ticket"]
        if (
            ticket["case"] == CASE
            or " ".join(ticket["question"].casefold().split()) == question
        ):
            raise CaseError("GM already has a checkpoint in another study or tranche")


def _binding(plan, started):
    return {
        "experiment": plan["experiment"],
        "registration": plan["registration"],
        "checkpoint_sha256": digest(started[CASE].encode()),
        "case": CASE,
    }


def _inspect(root, archive, folder, plan, witness):
    _history(root, archive, folder, plan)
    web_pilot._registration(folder, plan)
    started = web_pilot._started(folder)
    if set(started) - {CASE}:
        raise CaseError("Unknown confirmation assignment")
    if (witness.exists() or witness.is_symlink()) and (
        not started or load(witness) != _binding(plan, started)
    ):
        raise CaseError("Restore the original GM confirmation journal and checkpoint")
    rows, remaining = web_pilot._inspection(folder, plan, started)
    if rows[0]["provider_generations"] and not witness.is_file():
        raise CaseError("Restore the GM confirmation admission witness")
    return web_pilot._summary(plan, rows), remaining, started


def _claim(path, value):
    # Exclusive creation prevents a second checkout sharing this witness from admitting another run.
    # A partial file after a crash is intentionally consumed and requires reconciliation.
    with path.open("xb") as stream:
        stream.write(json_bytes(value))
        stream.flush()
        os.fsync(stream.fileno())
    sync_directory(path.parent)


def _folder(root):
    folder = root / "nov26" / RUN_NAME
    if any(p.is_symlink() for p in (root, folder.parent, folder)):
        raise CaseError("Invalid GM confirmation directory")
    return folder


def status(*, root=test_spend.RUNS, archive=test_spend.ARCHIVE, witness=None):
    plan, folder = prepare(), _folder(root)
    path = _witness(archive, witness)
    if not folder.exists():
        return _inspect(root, archive, folder, plan, path)[0]
    with own_run(folder):
        return _inspect(root, archive, folder, plan, path)[0]


def launch(
    expected,
    authorized,
    project_cap,
    credits,
    make_provider,
    *,
    root=test_spend.RUNS,
    archive=test_spend.ARCHIVE,
    historical=historical_spend,
    witness=None,
):
    plan, folder = prepare(), _folder(root)
    if expected != plan["registration"] or authorized != CAP:
        raise ValueError(
            "This confirmation requires its exact registration and USD 0.25 authorization"
        )
    folder.mkdir(parents=True, exist_ok=True)
    path = _witness(archive, witness)
    with own_run(folder):
        summary, remaining, started = _inspect(root, archive, folder, plan, path)
        if not remaining:
            return summary
        if path.exists() or path.is_symlink():
            raise CaseError(
                "A GM confirmation was already admitted; reconcile the original attempt"
            )
        with test_spend.test_budget(
            remaining, tranche=folder, root=root, archive=archive
        ):
            _history(root, archive, folder, plan)
            ledgers = [historical(), test_spend.report(root, archive)]
            paid = sum(Decimal(row["settled_estimate_usd"]) for row in ledgers)
            held = sum(Decimal(row["outstanding_usd"]) for row in ledgers)
            if not pilot.fundable(
                project_limit=project_cap,
                prior_settled=paid,
                outstanding=held,
                other_allocations=Decimal(0),
                credits_available=credits - held,
                approved=authorized - Decimal(summary["estimated_cost_usd"]),
                requested=remaining,
            ):
                raise ValueError(
                    "Insufficient confirmed project budget or credits for GM"
                )
            if prepare() != plan:
                raise CaseError(
                    "Generation candidate or operator code changed since registration"
                )
            if not (folder / "registration.json").exists():
                publish(folder / "registration.json", json_bytes(plan))
            (ticket,) = plan["assignments"]
            session = batch._session(folder, ticket)
            web_pilot._admit(folder, ticket, session, started)
            with own_run(folder / CASE), pause_on_signal() as pause:
                meter, prior = batch._restore(folder, ticket, session)
                if prior is not None or meter is None or meter.record["calls"]:
                    raise CaseError("GM already has a generation or decision")
                _claim(path, _binding(plan, started))
                provider = make_provider()
                if provider is None:
                    raise CaseError("An explicit provider is required")
                batch._generate(
                    folder, ticket, session, meter, provider, pause, started
                )
            return _inspect(root, archive, folder, plan, path)[0]


def reader_row(*, root=test_spend.RUNS, archive=test_spend.ARCHIVE, witness=None):
    plan, folder = prepare(), _folder(root)
    if not folder.is_dir():
        raise CaseError("No completed GM confirmation")
    with own_run(folder):
        summary, _, _ = _inspect(
            root, archive, folder, plan, _witness(archive, witness)
        )
        row = summary["assignments"][0]
        if row["state"] not in checkpoint.TERMINAL or not row["provider_generations"]:
            raise CaseError("Only a terminal billed GM confirmation can be graded")
        (ticket,) = plan["assignments"]
        _, result = batch._restore(
            folder, ticket, batch._session(folder, ticket, batch.ExportSession)
        )
        return (
            ticket,
            row["state"],
            release(result) if row["state"] in {"complete", "qualified"} else "",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("prepare")
    actions.add_parser("status")
    run = actions.add_parser("funded-run")
    run.add_argument("--registration", required=True)
    for name in ("authorized-usd", "confirmed-project-cap", "confirmed-credits"):
        run.add_argument("--" + name, type=Decimal, required=True)
    args = parser.parse_args()
    if args.action == "funded-run":
        from scripts.sol_provider import OpenAIResponses, project_key

        result = launch(
            args.registration,
            args.authorized_usd,
            args.confirmed_project_cap,
            args.confirmed_credits,
            lambda: OpenAIResponses(project_key(ROOT.parents[1] / ".env.local")),
        )
    else:
        offline()
        result = prepare() if args.action == "prepare" else status()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
