"""One independent team confirmation for position two of the signed, stopped study."""

import argparse
import subprocess
from decimal import Decimal
from pathlib import Path

from scripts.disney_hulu_case import CaseError, read_saved_file
from scripts.run_checkpoint import load
from scripts.sol_baseline import json_bytes

from .. import test_spend, web_pilot
from ..__main__ import offline
from ..evidence import ROOT, digest
from . import final_web_holdout as final
from . import gm_confirmation as confirmation
from . import recovery_validation as recovery

RUN_NAME = "signed-second-confirmation-pilot"
CAP = Decimal("0.25")
PARENT_PLAN = "36aa933860b2263f5ce018bfaa0b127ee7d2b726c3581d1478fcb4ce748098cb"
PARENT_STARTED = "7b260c821e0bc779fc8603840fc3217a13686104d929bb6f721249525e28262a"
SIGNER = "7f8b730909f73c94ad728f73b48cbb319b8af3432f2cd283f000ecb232710818"
WITNESS = "signed-second-confirmation-admission.json"
FIRST = "b6b713cb5335e9b694e2554c0993e1e1510cf46ad03618452c1f03376b4afa07"
# The signed study and its subsequent validation add two sealed, first-position charges
# to the earlier baseline. All 21 original tickets were checked before this confirmation.
ADDITIONAL = {
    FIRST: "9c870744dceb42d2fbffabbf56af8f1be3e9ea0d3e28072745b27ee320b29cd5",
    "0ef0382562a59d8edf4b31eb7423c41674ed513ddc3ab31763ece51ebf62010d": "7b03ed00a2e5b3c2d6a69589376a7ec1eabec45aa4ac8a0cc6ccb63959d33a8c",
}


def prepare():
    if (
        digest(read_saved_file(final.DATA / "lock.json")),
        digest(read_saved_file(final.DATA / "signer.pem")),
    ) != (recovery.PARENT_LOCK, SIGNER):
        raise CaseError("Original enrollment commitment changed")
    if digest(read_saved_file(recovery.BASELINE)) != recovery.BASELINE_SHA:
        raise CaseError("Pre-enrollment accounting commitment changed")
    study, _ = final.harness()
    enrolled = study.prepare()
    _, second = enrolled["assignments"]
    if not (study.CAP == web_pilot.PER_CASE == confirmation.CAP == CAP):
        raise CaseError("The three admission and metering caps must all equal USD 0.25")
    files = (
        Path(__file__),
        Path(__file__).with_name("second_confirmation_grade.py"),
        Path(confirmation.__file__),
        Path(recovery.__file__),
        Path(final.__file__),
        ROOT.parent / "financegym/spend.py",
    )
    plan = {
        "experiment": RUN_NAME,
        "parent_registration": recovery.PARENT_REG,
        "signed_lock_sha256": recovery.PARENT_LOCK,
        "candidate_enrollment_sha256": enrolled["registration"],
        "selection_position": 2,
        "maximum_usd": str(CAP),
        "seeded_editions": 0,
        "files_sha256": {p.name: digest(read_saved_file(p)) for p in files},
        "interpretation": "One new independent team confirmation on the second signed enrollment. The original stop and both original scores remain historical.",
    }
    reg = digest(json_bytes(plan))
    return {
        **plan,
        "registration": reg,
        "assignments": [{**second, "registration": reg}],
    }


def _history(root, archive, folder, plan):
    parent = root / "nov26" / final.RUN_NAME
    if (
        parent.is_symlink()
        or digest(read_saved_file(parent / "registration.json")) != PARENT_PLAN
        or digest(read_saved_file(parent / "started.json")) != PARENT_STARTED
    ):
        raise CaseError("Restore the exact original stopped registration and journal")
    enrollment = load(parent / "registration.json")
    first, old = enrollment["assignments"]
    (ticket,) = plan["assignments"]
    identity = ("case", "question", "cutoff", "arm", "source_mode", "cap_usd")
    if (
        enrollment["registration"] != recovery.PARENT_REG
        or any(ticket[k] != old[k] for k in identity)
        or (parent / old["case"]).exists()
    ):
        raise CaseError(
            "The second signed assignment no longer matches its unattempted original"
        )
    rows, live = test_spend._merged(root, archive)
    baseline = load(recovery.BASELINE) | ADDITIONAL
    if (
        FIRST not in live
        or any(
            k not in rows or digest(json_bytes(rows[k])) != h
            for k, h in baseline.items()
        )
        or live[FIRST]["state"] != "withheld"
        or live[FIRST]["path"]
        != (parent / first["case"] / "team").relative_to(root).as_posix()
    ):
        raise CaseError(
            "Restore the original withheld checkpoint and authenticated historical charges"
        )
    stopped = load(root / live[FIRST]["path"] / "run.json")
    if web_pilot._started(parent) != {first["case"]: stopped["checkpoint_id"]}:
        raise CaseError("First assignment differs from the original stop journal")
    for key, sha in stopped["web_receipts"].items():
        if (
            digest(
                read_saved_file(parent / first["case"] / "web-team" / (key + ".json"))
            )
            != sha
        ):
            raise CaseError("A recorded search from the original stopped case changed")

    def same(t):
        return t["case"] == ticket["case"] or " ".join(
            t["question"].casefold().split()
        ) == " ".join(ticket["question"].casefold().split())

    expected = (folder / ticket["case"] / "team").relative_to(root).as_posix()
    for k, row in rows.items():
        if k not in live:
            if k not in baseline or row["path"] == expected:
                raise CaseError(
                    "Restore missing private receipts before a new admission"
                )
        elif row["path"] != expected and same(
            load(root / row["path"] / "run.json")["ticket"]
        ):
            raise CaseError(
                "The selected event already has a checkpoint outside this confirmation"
            )
    for cohort in (root / "nov26").glob("*-pilot"):
        if cohort == folder or not (cohort / "started.json").exists():
            continue
        started = web_pilot._started(cohort)
        roster = load(cohort / "registration.json")["assignments"]
        if set(started) - {t["case"] for t in roster}:
            raise CaseError("Prior enrollment journal names an unknown assignment")
        if any(t["case"] in started and same(t) for t in roster):
            raise CaseError(
                "The selected event already appears in another admission journal"
            )


def _harness(root, archive):
    """Isolate study state while reusing the one-shot controller and its accounting."""
    job = final.isolated(confirmation)
    (ticket,) = prepare()["assignments"]
    job.CASE, job.RUN_NAME = ticket["case"], RUN_NAME
    job.prepare, job._history = prepare, _history
    portable = archive.with_name(WITNESS)
    job._witness = lambda _archive, _supplied: portable
    if (root, archive) == (test_spend.RUNS, test_spend.ARCHIVE):
        # Linked worktrees share an exclusive admission even before its portable copy is sealed.
        gitdir = subprocess.check_output(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=ROOT,
            text=True,
        ).strip()
        shared = Path(gitdir) / WITNESS
        if (shared.exists() or shared.is_symlink()) and read_saved_file(
            shared
        ) != read_saved_file(portable):
            raise CaseError("Restore the admission witness shared by linked worktrees")

        def claim(path, value):
            confirmation._claim(shared, value)
            confirmation._claim(path, value)

        job._claim = claim
    return job


def status(*, root=test_spend.RUNS, archive=test_spend.ARCHIVE):
    return _harness(root, archive).status(root=root, archive=archive)


def launch(
    expected,
    authorized,
    project_cap,
    credits,
    make_provider,
    *,
    root=test_spend.RUNS,
    archive=test_spend.ARCHIVE,
    historical=confirmation.historical_spend,
):
    relative = "nov26/" + RUN_NAME

    def guarded():
        provider = make_provider()
        if provider is None:
            raise CaseError("An explicit provider is required")
        return recovery.GuardedProvider(provider, root, archive, relative)

    return _harness(root, archive).launch(
        expected,
        authorized,
        project_cap,
        credits,
        guarded,
        root=root,
        archive=archive,
        historical=historical,
    )


def reader_row(root=test_spend.RUNS, archive=test_spend.ARCHIVE):
    return _harness(root, archive).reader_row(root=root, archive=archive)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("prepare")
    commands.add_parser("status")
    paid = commands.add_parser("funded-run")
    paid.add_argument("--registration", required=True)
    for name in ("authorized-usd", "confirmed-project-cap", "confirmed-credits"):
        paid.add_argument("--" + name, required=True, type=Decimal)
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
    public = {
        k: result[k]
        for k in (
            "registration",
            "maximum_usd",
            "seeded_editions",
            "selection_position",
            "signed_lock_sha256",
            "enrolled",
            "attempted",
            "released",
            "estimated_cost_usd",
        )
        if k in result
    }
    if args.action != "prepare":
        public["state"] = result["assignments"][0]["state"]
    print(json_bytes(public).decode(), end="")


if __name__ == "__main__":
    main()
