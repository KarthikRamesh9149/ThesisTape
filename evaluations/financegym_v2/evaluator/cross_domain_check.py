"""Run the four-event matched comparison. Only funded-run can construct a provider."""

import argparse
import json
from decimal import Decimal
from fractions import Fraction
from io import BytesIO
from pathlib import Path
from statistics import mean

from pypdf import PdfReader

from scripts.retrieval_archive import VisibleText
from scripts.sol_baseline import json_bytes

from .. import batch, pilot, test_spend
from ..__main__ import offline
from ..evidence import ROOT, day, digest
from ..workflow import Task, first_request
from . import paired_web_grade, paired_web_test
from .final_web_holdout import isolated

DATA = Path(__file__).with_name("cross_domain")
RUN = test_spend.RUNS / "nov26/cross-domain-pilot"
CAP = Decimal("0.25")


def load(name):
    return json.loads((DATA / name).read_bytes())


def prepare():
    assignments = []
    for index, item in enumerate(load("questions.json")):
        if set(item) != {"case", "cutoff", "question"} or day(item["cutoff"]) >= day(
            "2024-12-31"
        ):
            raise ValueError(
                "Each question requires a case, an earlier cutoff and the prompt alone"
            )
        task = Task(item["question"], item["cutoff"])
        arms = ("team", "single") if index % 2 else ("single", "team")
        for arm in arms:
            assignments.append(
                {
                    **item,
                    "event": item["case"],
                    "case": item["case"] + "-" + arm,
                    "arm": arm,
                    "cap_usd": str(CAP),
                    "source_mode": "public-web",
                    "first_request_sha256": digest(
                        json_bytes(first_request(task, arm))
                    ),
                }
            )
    if len(assignments) != 8 or len({a["case"] for a in assignments}) != 8:
        raise ValueError("Expected four paired events")
    files = (
        "questions.json",
        "rubric.json",
        "outcomes.json",
        "sources.lock.json",
        "protocol.md",
    )
    summary = {
        "workflow_sha256": pilot.registration(),
        "assignments_sha256": digest(json_bytes(assignments)),
        "files": {name: digest((DATA / name).read_bytes()) for name in files},
        "operator_sha256": digest(Path(__file__).read_bytes()),
        "harness_sha256": {
            module.__name__: digest(Path(module.__file__).read_bytes())
            for module in (
                paired_web_test,
                paired_web_grade,
                paired_web_grade.transfer_grade,
                batch,
            )
        },
        "maximum_usd": str(CAP * len(assignments)),
    }
    registration = digest(json_bytes(summary))
    return {
        **summary,
        "registration": registration,
        "assignments": [{**a, "registration": registration} for a in assignments],
    }


def verify_sources(cache):
    cases = {q["case"]: q for q in load("questions.json")}
    rubric, outcomes, locked = (
        load("rubric.json"),
        load("outcomes.json"),
        load("sources.lock.json"),
    )
    if cases.keys() != rubric.keys() or cases.keys() != outcomes.keys():
        raise ValueError("Questions and answer keys differ")
    confirmed = {}
    for role, rows in (("rubric", rubric), ("outcomes", outcomes)):
        for key, row in rows.items():
            if (day(row["available"]) <= day(cases[key]["cutoff"])) != (
                role == "rubric"
            ):
                raise ValueError("Reference falls on the wrong side of the case cutoff")
            if (
                len(rubric[key]["pre"]) != 4
                or outcomes[key]["verdict"] not in rubric[key]["directions"]
            ):
                raise ValueError("Invalid case rubric")
            is_pdf = row["source"].endswith(".pdf")
            name = f"{role}-{key}." + ("pdf" if is_pdf else "html")
            raw = (cache / name).read_bytes()
            if locked[name] != {"sha256": digest(raw), "bytes": len(raw)}:
                raise ValueError(f"Original source changed: {name}")
            if is_pdf:
                pages = PdfReader(BytesIO(raw)).pages
            else:
                visible = " ".join(VisibleText(raw).parts)
            for entry in row["witnesses"]:
                if is_pdf:
                    text = pages[entry["page"] - 1].extract_text() or ""
                    witness = entry["text"]
                else:
                    text, witness = visible, entry
                if witness.casefold() not in " ".join(text.casefold().split()):
                    raise ValueError(
                        f"Witness missing from registered original: {name}: {witness}"
                    )
            confirmed[name] = len(row["witnesses"])
    if locked.keys() != confirmed.keys():
        raise ValueError("Unexpected original source in manifest")
    return {
        "source_editions": len(confirmed),
        "verified_witnesses": confirmed,
        "model_calls": 0,
    }


def launch(
    registration, approval, project_cap, provider_factory, *, run=RUN, admission=None
):
    if (
        not isinstance(project_cap, Decimal)
        or not project_cap.is_finite()
        or project_cap <= 0
    ):
        raise ValueError("A confirmed project lifetime cap is required")
    # Reuse the paid matched study's accounting, per-assignment journals and resume
    # behavior. The cumulative test ledger still enforces the current $4 authorization.
    runner = isolated(paired_web_test)
    runner.prepare = prepare
    runner.CAP, runner.MAX = CAP, CAP * 8
    runner.FUNDED_PROJECT_CAP = project_cap
    return runner.launch(
        registration,
        approval,
        provider_factory,
        folder=run,
        witness=DATA / "admission.json" if admission is None else admission,
    )


def advancement(comparison, states):
    """Apply the registered four-event thresholds after the reader's grades have been sealed."""
    events = [q["case"] for q in load("questions.json")]
    arms = ("single", "team")
    expected = {(event, arm) for event in events for arm in arms}
    rows = comparison["assignments"]
    by_case = {(r["case"], r["arm"]): r for r in rows}
    if (
        len(rows) != len(expected)
        or by_case.keys() != expected
        or states.keys() != expected
    ):
        raise ValueError(
            "The advancement decision requires both arms for every registered event"
        )
    # Four historical and three reasoning criteria allow half marks. Recover
    # their exact rational means so that a tie stays a tie across event orders.
    historical = {
        k: Fraction(r["pre"]).limit_denominator(8) for k, r in by_case.items()
    }
    forward = {
        k: (Fraction(r["forward_process"]).limit_denominator(6) + r["realized"]) / 2
        for k, r in by_case.items()
    }
    pre = {arm: mean(historical[event, arm] for event in events) for arm in arms}
    outlook = {arm: mean(forward[event, arm] for event in events) for arm in arms}
    gains = [
        event for event in events if forward[event, "team"] > forward[event, "single"]
    ]
    complete = sum(state == "complete" for state in states.values())
    requirements = {
        "all_assignments_complete": complete == len(expected),
        "team_historical_at_least_68_percent": pre["team"] >= Fraction(68, 100),
        "team_forward_at_least_22_percent": outlook["team"] >= Fraction(22, 100),
        "team_historical_at_least_single": pre["team"] >= pre["single"],
        "team_forward_above_single": outlook["team"] > outlook["single"],
        "forward_gain_on_at_least_two_events": len(gains) >= 2,
    }
    return {
        "decision": "advance_to_broader_pilot"
        if all(requirements.values())
        else "hold",
        "requirements": requirements,
        "enrolled": len(expected),
        "complete": complete,
        "forward_gain_events": gains,
        "historical_percent": {arm: float(100 * pre[arm]) for arm in arms},
        "forward_percent": {arm: float(100 * outlook[arm]) for arm in arms},
        "sealed_grade_sha256": comparison["sealed_sha256"],
        "official_score": False,
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="action", required=True)
    commands.add_parser("prepare")
    commands.add_parser("verify").add_argument("cache", type=Path)
    paid = commands.add_parser("funded-run")
    paid.add_argument("--registration", required=True)
    paid.add_argument("--authorized-usd", type=Decimal, required=True)
    paid.add_argument("--confirmed-project-cap", type=Decimal, required=True)
    for action in ("blind", "seal", "score"):
        grading = commands.add_parser(action)
        grading.add_argument("directory", type=Path)
        if action != "blind":
            grading.add_argument("--sheet", type=Path, required=True)
    args = cli.parse_args()
    if args.action == "funded-run":
        from scripts.sol_provider import OpenAIResponses, project_key

        result = launch(
            args.registration,
            args.authorized_usd,
            args.confirmed_project_cap,
            lambda: OpenAIResponses(project_key(ROOT.parents[1] / ".env.local")),
        )
    else:
        offline()
        if args.action in {"blind", "seal", "score"}:
            paired_web_grade.grade(
                args.action,
                args.directory,
                getattr(args, "sheet", None),
                folder=RUN,
                data=DATA,
                decision=advancement,
            )
            return
        result = prepare() if args.action == "prepare" else verify_sources(args.cache)
    print(json_bytes(result).decode(), end="")


if __name__ == "__main__":
    main()
