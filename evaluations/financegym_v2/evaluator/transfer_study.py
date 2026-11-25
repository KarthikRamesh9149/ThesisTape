"""Three prospective, historically dated, paired tests over independently pinned publisher PDFs."""

import argparse
import json
import random
from decimal import Decimal
from pathlib import Path

from pydantic import ValidationError

from scripts.disney_hulu_case import CaseError
from scripts.research_team import check_configuration, new_record
from scripts.run_checkpoint import own_run, publish
from scripts.sol_baseline import json_bytes
from scripts.sol_provider import BudgetExhausted, OpenAIResponses, project_key
from scripts.team_meter import Meter

from .. import checkpoint, pilot, test_spend
from ..evidence import ROOT, day, digest, fetch, pdf_passages
from ..workflow import ModelContractError, Task, first_request, research

DATA = Path(__file__).with_name("transfer")
CACHE = ROOT.parents[1] / "runs/financegym-v2/nov26/transfer-cache"
RUN = CACHE.parent / "transfer-pilot"


def locked(name):
    lock = json.loads((DATA / "lock.json").read_bytes())
    raw = (DATA / name).read_bytes()
    if digest(raw) != lock[name]:
        raise ValueError("Transfer fixture changed after registration")
    return json.loads(raw)


def corpus(case, cache):
    source = case["source"]
    if day(source["available"]) > day(case["cutoff"]):
        raise ValueError("Publisher edition is newer than the question cutoff")
    return pdf_passages(source, (cache / (source["sha256"] + ".pdf")).read_bytes())


def plan():
    cases = locked("agent.json")["cases"]
    registration = digest(
        json_bytes(
            {
                "base": pilot.registration(),
                "fixture_lock": digest((DATA / "lock.json").read_bytes()),
                "runner": digest(Path(__file__).read_bytes()),
                "grader": digest(
                    Path(__file__).with_name("transfer_grade.py").read_bytes()
                ),
                "per_arm": str(pilot.PER_ARM),
                "source_mode": "paired_fixed_input",
            }
        )
    )
    rows = []
    rng = random.Random(20261126)
    for case in cases:
        task = Task(case["question"], case["cutoff"])
        arms = ["single", "team"]
        rng.shuffle(arms)
        for arm in arms:
            rows.append(
                {
                    "case": case["id"],
                    "question": task.question,
                    "cutoff": task.cutoff,
                    "arm": arm,
                    "family": case["family"],
                    "cap_usd": str(pilot.PER_ARM),
                    "registration": registration,
                    "first_request_sha256": digest(
                        json_bytes(first_request(task, arm))
                    ),
                }
            )
    if (
        len({r["case"] for r in rows}) != 3
        or len({(r["case"], r["arm"]) for r in rows}) != len(rows)
        or len(rows) != 6
        or pilot.PER_ARM * len(rows) > Decimal(2)
    ):
        raise ValueError("Invalid transfer cohort or budget")
    return {
        "registration": registration,
        "assignments": rows,
        "maximum_usd": str(pilot.PER_ARM * len(rows)),
    }


def verify(cache=CACHE, download=False):
    cases = locked("agent.json")["cases"]
    grades = {c["id"]: c for c in locked("grading.json")["cases"]}
    if len(grades) != len(cases) or {c["id"] for c in cases} != set(grades):
        raise ValueError("Evaluator cases differ")
    reader = {r["id"]: r["pre"] for r in locked("rubric.json")["cases"]}
    if reader != {k: g["pre"] for k, g in grades.items()}:
        raise ValueError("Reader rubric differs from the preregistered grading key")
    all_agent = {c["source"]["sha256"] for c in cases}
    all_later = {g["outcome"]["source"]["sha256"] for g in grades.values()}
    if all_agent & all_later:
        raise ValueError("Later and earlier edition overlap")
    if download:
        fetch(cache / "agent", rows=[c["source"] for c in cases])
        fetch(
            cache / "evaluator", rows=[g["outcome"]["source"] for g in grades.values()]
        )
    for side, allow in [("agent", all_agent), ("evaluator", all_later)]:
        if {p.name for p in (cache / side).iterdir()} != {s + ".pdf" for s in allow}:
            raise ValueError("Unregistered file in transfer cache: " + side)
    found = 0
    for c in cases:
        g = grades[c["id"]]
        later = g["outcome"]["source"]
        if day(later["available"]) <= day(c["cutoff"]):
            raise ValueError("Outcome edition predates forecast")
        source_sets = [
            (c["source"], corpus(c, cache / "agent"), g["pre"]),
            (
                later,
                pdf_passages(
                    later,
                    (cache / "evaluator" / (later["sha256"] + ".pdf")).read_bytes(),
                ),
                [g["outcome"]["measurement"]],
            ),
        ]
        for source, blocks, criteria in source_sets:
            for item in criteria:
                if item["source"] != source["id"] or not any(
                    b.locator == f"p. {item['page']}"
                    and item["witness"].casefold() in b.text.casefold()
                    for b in blocks
                ):
                    raise ValueError(f"Unresolved transfer witness: {item}")
                found += 1
    return {
        "cases": len(cases),
        "assignments": len(plan()["assignments"]),
        "verified_editions": len(all_agent | all_later),
        "criterion_witnesses": found,
    }


def restore(folder, row, passages):
    record = checkpoint.saved_record(folder, row)
    if record is None:
        return None, None, Decimal(0)
    check_configuration(record, checkpoint.configuration(row, passages))
    meter = Meter(folder, record, None, continuing=True)
    result, paid, error = checkpoint.inspect(meter)
    task = Task(row["question"], row["cutoff"])
    if result is None and error:
        result, paid = checkpoint.finish(meter, checkpoint.failed(task, error))
    replay = checkpoint.replay(record, passages, result)
    if result is None:
        if replay is not None:
            result, paid = checkpoint.finish(meter, replay)
        elif record.get("finishing") or (folder / "result.json").exists():
            raise CaseError("Incomplete published decision cannot be reconstructed")
        elif paid == Decimal(row["cap_usd"]):
            result, paid = checkpoint.finish(
                meter, checkpoint.failed(task, "BudgetExhausted")
            )
    return record, result, paid


def generate(folder, row, passages, record, provider):
    task = Task(row["question"], row["cutoff"])
    if record is None:
        if folder.exists():
            folder.rmdir()
        meter = Meter(
            folder,
            new_record(
                checkpoint.configuration(row, passages), folder, Decimal(row["cap_usd"])
            ),
            provider,
        )
    else:
        meter = Meter(folder, record, provider, continuing=True)
    try:
        result = research(task, lambda jobs, cutoff: passages, meter, arm=row["arm"])
    except (BudgetExhausted, ValidationError, ModelContractError) as exc:
        result = checkpoint.failed(task, type(exc).__name__)
    except CaseError:
        error = checkpoint.billed_output_failure(folder, meter.record)
        if error is None:
            raise
        result = checkpoint.failed(task, error)
    return checkpoint.finish(meter, result)


def launch(expected, authorized, make_provider, *, root=RUN, cache=CACHE):
    p = plan()
    if (
        p["registration"] != expected
        or not authorized.is_finite()
        or not Decimal(0) < authorized <= Decimal(2)
    ):
        raise ValueError("Unknown registration or unsupported test authorization")
    # The generation path only opens agent.json and agent PDF bytes. The grading key's
    # hash is registered, but no grading text or outcome document can enter a request.
    cases = {c["id"]: corpus(c, cache / "agent") for c in locked("agent.json")["cases"]}
    root.mkdir(parents=True, exist_ok=True)
    with own_run(root):
        saved = root / "registration.json"
        if saved.exists() and saved.read_bytes() != json_bytes(p):
            raise ValueError("Existing assignments belong to a different registration")
        existing = {path.parent for path in root.glob("*/*/run.json")}
        folders = {root / row["case"] / row["arm"] for row in p["assignments"]}
        if existing - folders:
            raise ValueError("Unregistered assignment in transfer directory")
        if not saved.exists():
            if existing:
                raise ValueError("Existing assignments lack their cohort registration")
            publish(saved, json_bytes(p))
        finished, pending, spent = {}, [], Decimal(0)
        for row in p["assignments"]:
            folder = root / row["case"] / row["arm"]
            passages = cases[row["case"]]
            record, result, paid = restore(folder, row, passages)
            spent += paid
            if result is None:
                pending.append((folder, row, passages, record, paid))
            else:
                finished[str(folder.relative_to(root))] = {
                    "state": result["state"],
                    "cost_usd": str(paid),
                }
        remaining = sum(
            (Decimal(row["cap_usd"]) - paid for _, row, _, _, paid in pending),
            Decimal(0),
        )
        if spent + remaining > authorized:
            raise ValueError("Transfer cohort exceeds authorized commitment")
        if pending:
            with test_spend.test_budget(remaining, tranche=root):
                provider = make_provider()
                if provider is None:
                    raise ValueError("An explicit generation provider is required")
                for folder, row, passages, record, _ in pending:
                    folder.parent.mkdir(parents=True, exist_ok=True)
                    result, paid = generate(folder, row, passages, record, provider)
                    finished[str(folder.relative_to(root))] = {
                        "state": result["state"],
                        "cost_usd": str(paid),
                    }
        return finished


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("prepare", "fetch", "verify"):
        sub.add_parser(name)
    run = sub.add_parser("funded-run")
    run.add_argument("--registration", required=True)
    run.add_argument("--authorized-usd", type=Decimal, required=True)
    args = parser.parse_args()
    if args.action == "funded-run":
        value = launch(
            args.registration,
            args.authorized_usd,
            lambda: OpenAIResponses(project_key(ROOT.parents[1] / ".env.local")),
        )
    else:
        if args.action != "fetch":
            from ..__main__ import offline

            offline()
        value = (
            plan()
            if args.action == "prepare"
            else verify(download=args.action == "fetch")
        )
    print(json.dumps(value, indent=2))


if __name__ == "__main__":
    main()
