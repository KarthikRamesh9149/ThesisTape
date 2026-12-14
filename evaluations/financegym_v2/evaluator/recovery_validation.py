"""Exercise the frozen final-batch recovery once on the first eligible original withheld assignment."""

import argparse
import json
from decimal import Decimal
from pathlib import Path

from evaluations.financegym.spend import report as historical_spend
from scripts.disney_hulu_case import CaseError, read_saved_file
from scripts.research_team import new_record
from scripts.run_checkpoint import load, own_run, pause_on_signal, publish
from scripts.sol_baseline import json_bytes
from scripts.team_meter import Meter

from .. import batch, batch_recovery, checkpoint, pilot, test_spend, web_pilot
from ..__main__ import offline
from ..evidence import ROOT, digest
from . import final_web_holdout as final
from .gm_confirmation import _claim

PROTOCOL = Path(__file__).with_name("recovery_validation_protocol.json")
BASELINE = PROTOCOL.with_name("recovery_validation_baseline.json")
PROTOCOL_SHA = "3290ddd824f2669bdead64944607d95fedd0d561e647662b15a347e9adc1418e"
BASELINE_SHA = "f8b312101381bef44d6b5454b8eb389acd54655e80af3f43d2ea73d48fb84045"
PARENT_REG = "188d763ff641ad3b5e28a0daa0c7e1d0949892ea037bae84a53a7c887c86f50b"
PARENT_LOCK = "b3d864592fb09795046553906dc98c37d902aa831d2316cdf72f4ad7c5a9dfbc"
RUN_NAME = "final-recovery-validation-pilot"
CAP, ORIGINAL = Decimal("0.10"), Decimal("0.25")


def prepare():
    if (
        digest(read_saved_file(PROTOCOL)),
        digest(read_saved_file(BASELINE)),
        digest(read_saved_file(final.DATA / "lock.json")),
    ) != (PROTOCOL_SHA, BASELINE_SHA, PARENT_LOCK):
        raise CaseError(
            "Recovery rules, admitted history or original signed enrollment changed"
        )
    study, _ = final.harness()
    parent = study.prepare()
    if parent["registration"] != PARENT_REG:
        raise CaseError("Restore final diagnostic production candidate 8e32a6a")
    plan = {
        "experiment": RUN_NAME,
        "parent_registration": PARENT_REG,
        "protocol_sha256": PROTOCOL_SHA,
        "operator_sha256": digest(read_saved_file(Path(__file__))),
        "admission_helper_sha256": digest(
            read_saved_file(Path(__file__).with_name("gm_confirmation.py"))
        ),
        "baseline_sha256": BASELINE_SHA,
        "original_case_cap_usd": str(ORIGINAL),
        "maximum_new_usd": str(CAP),
    }
    return {**plan, "registration": digest(json_bytes(plan))}, parent


def _history(root, archive, child_area, parent_area):
    merged, live = test_spend._merged(root, archive)
    previous = load(BASELINE)
    if any(
        k not in merged or digest(json_bytes(merged[k])) != h
        for k, h in previous.items()
    ):
        raise CaseError(
            "Restore the original authenticated pre-enrollment charge history"
        )
    enrolled = tuple(
        p.relative_to(root).as_posix() + "/" for p in (child_area, parent_area)
    )
    for key, row in merged.items():
        if key in previous:
            continue
        if key not in live:
            raise CaseError(
                "Restore post-registration private receipts before validating a single recovery"
            )
        if not row["path"].startswith(enrolled):
            ticket = load(root / row["path"] / "run.json")["ticket"]
            if (
                ticket.get("original_registration") == PARENT_REG
                or ticket.get("registration") == PARENT_REG
            ):
                raise CaseError(
                    "A matching original or recovery already exists outside its registered location"
                )
    return merged


def _selection(parent_area, parent, rows, plan, child_area, started):
    web_pilot._registration(parent_area, parent)
    if not (parent_area / "registration.json").is_file():
        raise CaseError("Original tranche has not started")
    original_started = web_pilot._started(parent_area)
    if set(original_started) - {t["case"] for t in parent["assignments"]}:
        raise CaseError("Unregistered original assignment")
    stop, candidates, status = False, [], []
    for ticket in parent["assignments"]:
        case = ticket["case"]
        if (
            Decimal(ticket["cap_usd"]) != ORIGINAL
            or ticket["arm"] != "team"
            or ticket["source_mode"] != "public-web"
        ):
            raise CaseError("Invalid original allowance or evidence mode")
        original_folder = parent_area / case / "team"
        if case not in original_started:
            if not stop or (original_folder / "run.json").exists():
                raise CaseError(
                    "Incomplete enrollment or unexpected original checkpoint"
                )
            status.append({"case": case, "state": "unattempted"})
            continue
        key = digest(original_started[case].encode())
        charged = rows.get(key)
        if (
            stop
            or not charged
            or charged["state"] not in checkpoint.TERMINAL
            or Decimal(charged["held"])
            or not original_folder.is_dir()
        ):
            raise CaseError("Restore both final dispositions and all original receipts")
        session = batch._session(parent_area, ticket)
        meter, result = batch._restore(parent_area, ticket, session)
        batch._check_started(original_started, ticket, meter)
        if (
            result is None
            or result["state"] != charged["state"]
            or meter.spent != Decimal(charged["settled"])
        ):
            raise CaseError("Original decision or receipt does not replay")
        status.append(
            {
                "case": case,
                "state": result["state"],
                "estimated_cost_usd": str(meter.spent),
            }
        )
        if result["state"] in {"failed", "withheld"}:
            stop = True
        if result["state"] == "withheld" and meter.ids:
            cap = min(CAP, ORIGINAL - meter.spent)
            if cap > 0:
                # inspect_job subtracts the original settlement from the effective combined ceiling.
                bounded = {
                    **ticket,
                    "registration": plan["registration"],
                    "original_registration": PARENT_REG,
                    "original_case_cap_usd": str(ORIGINAL),
                    "cap_usd": str(meter.spent + cap),
                }
                job = batch_recovery.inspect_job(
                    child_area / case / "team",
                    bounded,
                    session,
                    meter,
                    result,
                    started.get(case),
                )
                if job:
                    if job.cap != cap:
                        raise CaseError(
                            "Recovery exceeds its authorized residual allowance"
                        )
                    candidates.append(job)
    if len(candidates) > 1:
        raise CaseError("Unexpected extra eligible source after a frozen stop")
    return status, next(iter(candidates), None)


def _inspect(root, archive, child_area, parent_area, plan, parent, witness):
    rows = _history(root, archive, child_area, parent_area)
    started = web_pilot._started(child_area)
    enrollment, job = _selection(parent_area, parent, rows, plan, child_area, started)
    case = job.ticket["case"] if job else None
    admitted = {case} if job else set()
    if set(started) - admitted:
        raise CaseError("The recovery selection differs from its one-time journal")
    registered = {**plan, "assignments": [job.ticket] if job else []}
    web_pilot._registration(child_area, registered)
    chosen_key = digest(started[case].encode()) if case in started else None
    binding = (
        {
            "registration": plan["registration"],
            "parent_result_sha256": job.ticket["parent_result_sha256"],
            "parent_checkpoint_sha256": digest(
                job.ticket["parent_checkpoint"].encode()
            ),
            "case": case,
            "child_checkpoint_sha256": chosen_key,
        }
        if job
        else None
    )
    if witness.exists() or witness.is_symlink():
        if not chosen_key or load(witness) != binding or not job.meter:
            raise CaseError(
                "Restore the checkpoint matching the permanent admission witness"
            )
    elif job and job.meter and (job.meter.record["events"] or job.result):
        raise CaseError("Missing permanent recovery admission witness")
    parent_path_prefix = parent_area.relative_to(root).as_posix() + "/"
    parent_ledger = {
        key for key, row in rows.items() if row["path"].startswith(parent_path_prefix)
    }
    expected = {
        digest(ident.encode()) for ident in web_pilot._started(parent_area).values()
    }
    if parent_ledger != expected:
        raise CaseError("Incomplete source enrollment charge ledger")
    within = [
        key
        for key, r in rows.items()
        if r["path"].startswith(child_area.relative_to(root).as_posix() + "/")
    ]
    disk_key = (
        digest(job.meter.record["checkpoint_id"].encode())
        if job and job.meter
        else None
    )
    if len(within) > 1 or within and disk_key != within[0]:
        raise CaseError("Restore the one originally admitted child")
    info = {
        "registration": plan["registration"],
        "original_enrollment": enrollment,
        "selected": case,
        "state": (
            job.result["state"]
            if job.result
            else "in_progress"
            if job.meter
            else "eligible"
        )
        if job
        else "no_eligible_parent",
        "original_state": "withheld" if job else None,
        "original_result_sha256": job.ticket["parent_result_sha256"] if job else None,
        "original_estimated_usd": job.ticket["parent_settled_usd"] if job else None,
        "child_cap_usd": str(job.cap) if job else None,
        "child_estimated_usd": str(job.meter.spent) if job and job.meter else "0",
        "child_generations": len(job.meter.ids) if job and job.meter else 0,
        "child_remaining_findings": job.result["reasons"]
        if job and job.result
        else None,
        "child_report_sha256": job.result.get("memo_sha256")
        if job and job.result
        else None,
    }
    if job:
        info["original_findings"] = job.parent["reasons"]
        info["verified_source_packet_sha256"] = digest(
            json_bytes(job.parent["evidence"])
        )
        if job.result and job.result.get("history"):
            info["independent_reviewer_resolutions"] = job.result["history"][-1][
                "review"
            ]["resolutions"]
        info["combined_estimated_usd"] = str(
            Decimal(info["original_estimated_usd"])
            + Decimal(info["child_estimated_usd"])
        )
    return info, job, registered, started, binding


class GuardedProvider:
    def __init__(self, provider, root, archive, relative):
        self.provider, self.root, self.archive, self.relative = (
            provider,
            root,
            archive,
            relative,
        )

    def count(self, prompt):
        # A conflicting receipt on the writer must prevent the reviewer from being funded.
        test_spend.check_commitment(self.relative, Decimal(0), self.root, self.archive)
        return self.provider.count(prompt)

    def generate(self, payload):
        return self.provider.generate(payload)


def execute(
    *,
    expected=None,
    authorized=None,
    credits=None,
    project_cap=None,
    make_provider=None,
    root=test_spend.RUNS,
    archive=test_spend.ARCHIVE,
    historical=historical_spend,
):
    plan, parent = prepare()
    funded = make_provider is not None
    if funded and (expected != plan["registration"] or authorized != CAP):
        raise CaseError(
            "This independent recovery requires its exact registration and maximum USD 0.10 authorization"
        )
    child, source = root / "nov26" / RUN_NAME, root / "nov26" / final.RUN_NAME
    witness = archive.with_name("final-recovery-validation-admission.json")
    if (
        any(p.is_symlink() for p in (root, root / "nov26", child, source))
        or not source.is_dir()
    ):
        raise CaseError("Restore the original tranche at its registered location")
    child.mkdir(parents=True, exist_ok=True)
    with own_run(child), own_run(source), test_spend.project_guard(root):
        relative = child.relative_to(root).as_posix()
        info, job, registered, started, binding = _inspect(
            root, archive, child, source, plan, parent, witness
        )
        test_spend.check_commitment(relative, Decimal(0), root, archive)
        if not funded or job is None or job.result is not None:
            return info
        paid = job.meter.spent if job.meter else Decimal(0)
        remaining = job.cap - paid
        if remaining <= 0:
            raise CaseError("No additional money remains for this recovery")
        test_spend.check_commitment(relative, remaining, root, archive)
        past, current = historical(), test_spend.report(root, archive)
        held = Decimal(past["outstanding_usd"]) + Decimal(current["outstanding_usd"])
        if not pilot.fundable(
            project_limit=project_cap,
            prior_settled=Decimal(past["settled_estimate_usd"])
            + Decimal(current["settled_estimate_usd"]),
            outstanding=held,
            other_allocations=Decimal(0),
            credits_available=credits - held,
            approved=authorized - paid,
            requested=remaining,
        ):
            raise CaseError(
                "Insufficient confirmed project funds or credit for this single recovery"
            )
        if prepare() != (plan, parent):
            raise CaseError("Frozen code or enrollment changed during validation")
        if not (child / "registration.json").exists():
            publish(child / "registration.json", json_bytes(registered))
        if job.meter is None:
            if job.folder.exists():
                job.folder.rmdir()
            record = new_record(job.configuration, job.folder, job.cap)
            job.meter = Meter(job.folder, record, None)
        case = job.ticket["case"]
        if case not in started:
            started[case] = job.meter.record["checkpoint_id"]
            publish(child / "started.json", json_bytes(started))
        binding["child_checkpoint_sha256"] = digest(started[case].encode())
        if not witness.exists():
            _claim(witness, binding)
        if load(witness) != binding:
            raise CaseError("Another checkout already admitted this recovery")
        provider = make_provider()
        if provider is None:
            raise CaseError("An explicit provider is required")
        provider = GuardedProvider(provider, root, archive, relative)
        with pause_on_signal() as pause:
            batch_recovery.generate(
                job, provider, pause, child / "started.json", started, case
            )
        return _inspect(root, archive, child, source, plan, parent, witness)[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    subs.add_parser("prepare")
    subs.add_parser("status")
    run = subs.add_parser("funded-run")
    run.add_argument("--registration", required=True)
    for name in ("authorized-usd", "confirmed-credits", "confirmed-project-cap"):
        run.add_argument("--" + name, type=Decimal, required=True)
    args = parser.parse_args()
    if args.action == "funded-run":
        from scripts.sol_provider import OpenAIResponses, project_key

        result = execute(
            expected=args.registration,
            authorized=args.authorized_usd,
            credits=args.confirmed_credits,
            project_cap=args.confirmed_project_cap,
            make_provider=lambda: OpenAIResponses(
                project_key(ROOT.parents[1] / ".env.local")
            ),
        )
    else:
        offline()
        result = prepare()[0] if args.action == "prepare" else execute()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
