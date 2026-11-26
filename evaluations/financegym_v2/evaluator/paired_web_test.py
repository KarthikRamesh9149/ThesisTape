"""Run the registered two-event transfer comparison inside the shared test budget."""

import argparse
import json
from decimal import Decimal
from pathlib import Path

from evaluations.financegym.spend import report as historical
from scripts.research_team import new_record
from scripts.run_checkpoint import own_run, pause_on_signal, publish
from scripts.sol_baseline import json_bytes
from scripts.team_meter import Meter, verify_ledger

from .. import batch, checkpoint, pilot, test_spend, web_pilot
from ..evidence import ROOT, digest
from ..workflow import Task, first_request
from .gm_confirmation import _claim

DATA = Path(__file__).with_name("paired_transfer")
FOLDER = test_spend.RUNS / "nov26/paired-transfer-pilot"
CAP = Decimal("0.1675")
MAX = CAP * 4
FUNDED_PROJECT_CAP = Decimal("142.938364275")


def prepare():
    questions = json.loads((DATA / "questions.json").read_bytes())
    tickets = []
    for item, order in zip(
        questions, [("single", "team"), ("team", "single")], strict=True
    ):
        task = Task(item["question"], item["cutoff"])
        for arm in order:
            tickets.append(
                {
                    **item,
                    "case": item["case"] + "-" + arm,
                    "event": item["case"],
                    "arm": arm,
                    "cap_usd": str(CAP),
                    "source_mode": "public-web",
                    "first_request_sha256": digest(
                        json_bytes(first_request(task, arm))
                    ),
                }
            )
    files = [DATA / f for f in ("questions.json", "rubric.json", "protocol.md")]
    files += [Path(__file__), Path(batch.__file__)]
    plan = {
        "workflow": pilot.registration(),
        "files": {p.name: digest(p.read_bytes()) for p in files},
        "assignments_sha256": digest(json_bytes(tickets)),
        "maximum_usd": str(MAX),
    }
    reg = digest(json_bytes(plan))
    return {
        **plan,
        "registration": reg,
        "assignments": [{**t, "registration": reg} for t in tickets],
    }


def inspect(folder, plan, witness):
    registered = (folder / "registration.json").exists()
    started = web_pilot._started(folder)
    tickets = plan["assignments"]
    batch._validate_journal(started, tickets, False)
    expected_dirs = {folder / t["case"] / t["arm"] for t in tickets}
    if {p.parent for p in folder.glob("*/*/run.json")} - expected_dirs:
        raise ValueError("Unregistered assignment in the matched test")
    if registered:
        batch._registered(folder, plan)
    elif started or witness.exists() or any(p.exists() for p in expected_dirs):
        raise ValueError("Restore the original registration before continuing")
    restored = []
    ids = set()
    for t in tickets:
        session = batch._session(folder, t)
        meter, result = batch._restore(folder, t, session)
        batch._check_started(started, t, meter)
        if meter:
            batch._track_ids(meter, ids)
        restored.append((t, session, meter, result))
    if witness.exists():
        if len(started) != len(tickets) or json.loads(witness.read_bytes()) != binding(
            plan, started
        ):
            raise ValueError(
                "Restore the four original checkpoints and admission journal"
            )
    elif any(m and m.record["calls"] for _, _, m, _ in restored):
        raise ValueError("Restore the paid test admission witness")
    return started, restored


def binding(plan, started):
    return {
        "registration": plan["registration"],
        "journal_sha256": digest(json_bytes(started)),
    }


def launch(
    expected,
    approved,
    provider_factory,
    *,
    folder=FOLDER,
    archive=test_spend.ARCHIVE,
    witness=DATA / "admission.json",
    historical_spend=historical,
):
    plan = prepare()
    if expected != plan["registration"] or approved != MAX:
        raise ValueError(
            "Funding requires the registered four reports and their exact ceiling"
        )
    root = folder.parents[1]
    folder.mkdir(parents=True, exist_ok=True)
    with test_spend.project_guard(root), own_run(folder):
        started, restored = inspect(folder, plan, witness)
        remaining = sum(
            (
                CAP - (verify_ledger(m.record, partial=True)[0] if m else 0)
                for _, _, m, result in restored
                if result is None
            ),
            Decimal(0),
        )
        test_spend.check_commitment(
            folder.relative_to(root).as_posix(), remaining, root, archive
        )
        if remaining:
            previous = historical_spend()
            campaign = test_spend.report(root, archive)
            prior = sum(
                Decimal(r["settled_estimate_usd"]) for r in (previous, campaign)
            )
            held = sum(Decimal(r["outstanding_usd"]) for r in (previous, campaign))
            if not pilot.fundable(
                project_limit=FUNDED_PROJECT_CAP,
                prior_settled=prior,
                outstanding=held,
                other_allocations=Decimal(0),
                credits_available=test_spend.TEST_LIMIT
                - Decimal(campaign["settled_estimate_usd"])
                - held,
                approved=approved,
                requested=remaining,
            ):
                raise ValueError(
                    "Four registered assignments exceed the funded test headroom"
                )
            if not (folder / "registration.json").exists():
                batch._registered(folder, plan, create=True)
            # Reserve all four private identities before any provider request. A missing paid
            # checkpoint or a second checkout cannot silently allocate fresh identities.
            for t, session, meter, _ in restored:
                if meter is None:
                    target = folder / t["case"] / t["arm"]
                    record = new_record(
                        checkpoint.configuration(t, session), target, CAP
                    )
                    meter = Meter(target, record, None)
                started[t["case"]] = meter.record["checkpoint_id"]
            publish(folder / "started.json", json_bytes(started))
            if not witness.exists():
                _claim(witness, binding(plan, started))
            provider = provider_factory()
            with pause_on_signal() as pause:
                for t, session, _, prior_result in restored:
                    if prior_result is not None:
                        continue
                    if pause.is_set():
                        break
                    if prepare()["registration"] != expected:
                        raise ValueError("Configuration changed after enrolment")
                    parent = folder / t["case"]
                    with own_run(parent):
                        meter, result = batch._restore(folder, t, session)
                        batch._check_started(started, t, meter)
                        if result is None:
                            batch._generate(
                                folder, t, session, meter, provider, pause, started
                            )
        _, restored = inspect(folder, plan, witness)
        ledger = test_spend.report(root, archive)
        return {
            "terminal": sum(r is not None for *_, r in restored),
            "campaign": ledger,
        }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["prepare", "funded-run"])
    p.add_argument("--registration")
    p.add_argument("--authorized-usd", type=Decimal)
    a = p.parse_args()
    if a.action == "funded-run":
        from scripts.sol_provider import OpenAIResponses, project_key

        result = launch(
            a.registration,
            a.authorized_usd,
            lambda: OpenAIResponses(project_key(ROOT.parents[1] / ".env.local")),
        )
    else:
        result = prepare()
    print(json_bytes(result).decode(), end="")


if __name__ == "__main__":
    main()
