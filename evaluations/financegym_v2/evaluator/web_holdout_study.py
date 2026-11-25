"""Two independently registered, unseeded public-web questions for the production team path."""

import argparse
import json
from decimal import Decimal
from pathlib import Path

from scripts.disney_hulu_case import CaseError
from scripts.run_checkpoint import own_run, pause_on_signal, publish
from scripts.sol_baseline import json_bytes
from scripts.sol_provider import OpenAIResponses, project_key

from .. import batch, checkpoint, pilot, test_spend, web_pilot
from ..__main__ import offline
from ..evidence import ROOT, day, digest, fetch, pdf_passages
from ..workflow import Task, first_request

DATA = Path(__file__).with_name("web_holdout")
RUN_NAME = "unseeded-pilot"
CACHE = test_spend.RUNS / "nov26/web-holdout-cache"
CAP = Decimal("0.25")
MAX = 2 * CAP


def locked(name):
    checks = json.loads((DATA / "lock.json").read_bytes())
    raw = (DATA / name).read_bytes()
    if digest(raw) != checks[name]:
        raise ValueError("Preregistered web holdout file changed")
    return json.loads(raw)


def prepare():
    cases = locked("questions.json")
    if (
        len(cases) != 2
        or len({c["id"] for c in cases}) != 2
        or any(
            set(c) != {"id", "question", "cutoff"}
            or day(c["cutoff"]) >= day("2024-12-31")
            for c in cases
        )
    ):
        raise ValueError("Expected two independent earlier questions only")
    anchors = [
        Path(__file__),
        Path(__file__).with_name("web_holdout_grade.py"),
        Path(__file__).with_name("transfer_grade.py"),
        *sorted(ROOT.glob("*.py")),
    ]
    registration = digest(
        json_bytes(
            {
                "policy": pilot.registration(),
                "files": {p.name: digest(p.read_bytes()) for p in anchors},
                "rubric_lock": digest((DATA / "lock.json").read_bytes()),
                "maximum_usd": str(MAX),
            }
        )
    )
    rows = []
    for case in cases:
        task = Task(case["question"], case["cutoff"])
        rows.append(
            {
                "case": case["id"],
                "arm": "team",
                "source_mode": "public-web",
                "question": task.question,
                "cutoff": task.cutoff,
                "cap_usd": str(CAP),
                "registration": registration,
                "first_request_sha256": digest(json_bytes(first_request(task, "team"))),
            }
        )
    return {
        "registration": registration,
        "assignments": rows,
        "maximum_usd": str(MAX),
        "seeded_editions": 0,
        "interpretation": "Two unrelated questions require live source discovery. Team-only descriptive diagnostic. An unreleased report halts further paid work.",
    }


def verify(cache=CACHE, download=False):
    cases = locked("questions.json")
    seen = 0
    ids = {c["id"] for c in cases}
    for kind, key, folder in [
        ("pre", "grader/rubric.json", "rubric"),
        ("post", "grader/outcomes.json", "outcome"),
    ]:
        marks = locked(key)
        if set(marks) != ids:
            raise ValueError("Missing rubric")
        editions = [m["source"] for m in marks.values()]
        if download:
            fetch(cache / folder, rows=editions)
        if {p.name for p in (cache / folder).iterdir()} != {
            s["sha256"] + ".pdf" for s in editions
        }:
            raise ValueError("Unexpected publisher edition in verifier cache")
        for c in cases:
            entry = marks[c["id"]]
            s = entry["source"]
            if (day(s["available"]) <= day(c["cutoff"])) != (kind == "pre"):
                raise ValueError("Evaluator witness is on the wrong side of cutoff")
            blocks = pdf_passages(
                s, (cache / folder / (s["sha256"] + ".pdf")).read_bytes()
            )
            for item in entry["items"]:
                if not any(
                    b.locator == f"p. {item['page']}"
                    and item["witness"].casefold() in b.text.casefold()
                    for b in blocks
                ):
                    raise ValueError(f"Missing evaluator passage: {s['id']} {item}")
                seen += 1
    return {
        "verified_editions": 4,
        "page_witnesses": seen,
        "questions": len(cases),
        "seeded_editions": 0,
    }


def launch(
    expected,
    authorized,
    make_provider,
    *,
    root=test_spend.RUNS,
    archive=test_spend.ARCHIVE,
):
    plan = prepare()
    if expected != plan["registration"] or authorized != MAX:
        raise ValueError(
            "Requires the frozen registration and the full $0.50 test authorization"
        )
    folder = root / "nov26" / RUN_NAME
    folder.mkdir(exist_ok=True, parents=True)
    with own_run(folder):
        web_pilot._registration(folder, plan)
        started = web_pilot._started(folder)
        if set(started) - {r["case"] for r in plan["assignments"]}:
            raise ValueError("Unknown started assignment")
        rows, remaining = web_pilot._inspection(folder, plan, started)
        summary = web_pilot._summary(plan, rows)
        if summary["stopped_on"] or not remaining:
            test_spend.report(root, archive)
            return summary
        if Decimal(summary["estimated_cost_usd"]) + remaining > authorized:
            raise ValueError("Unfunded web holdout assignments")
        with (
            test_spend.test_budget(
                remaining, tranche=folder, root=root, archive=archive
            ),
            pause_on_signal() as pause,
        ):
            reg = folder / "registration.json"
            if not reg.exists():
                publish(reg, json_bytes(plan))
            provider = make_provider()
            if provider is None:
                raise ValueError("An explicit provider is required")
            for ticket, row in zip(plan["assignments"], rows, strict=True):
                if row["state"] in checkpoint.TERMINAL:
                    continue
                if pause.is_set():
                    break
                if prepare()["registration"] != expected:
                    raise ValueError("Candidate changed during web diagnostic")
                session = batch._session(folder, ticket)
                case_dir = folder / ticket["case"]
                case_dir.mkdir(exist_ok=True)
                with own_run(case_dir):
                    meter, prior = batch._restore(folder, ticket, session)
                    if prior is not None:
                        raise CaseError("Decision changed under the cohort lock")
                    batch._generate(
                        folder, ticket, session, meter, provider, pause, started
                    )
                rows, _ = web_pilot._inspection(folder, plan, started)
                test_spend.report(root, archive)
                summary = web_pilot._summary(plan, rows)
                if summary["stopped_on"]:
                    break
            return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    for name in ["verify", "fetch", "prepare"]:
        subs.add_parser(name)
    run = subs.add_parser("funded-run")
    run.add_argument("--registration", required=True)
    run.add_argument("--authorized-usd", type=Decimal, required=True)
    a = parser.parse_args()
    if a.action == "funded-run":
        value = launch(
            a.registration,
            a.authorized_usd,
            lambda: OpenAIResponses(project_key(ROOT.parents[1] / ".env.local")),
        )
    else:
        if a.action != "fetch":
            offline()
        value = (
            prepare() if a.action == "prepare" else verify(download=a.action == "fetch")
        )
    print(json.dumps(value, indent=2))


if __name__ == "__main__":
    main()
