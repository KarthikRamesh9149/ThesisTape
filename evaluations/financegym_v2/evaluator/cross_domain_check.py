"""Prepare a future eight-report comparison and verify the evaluator's original sources offline."""

import argparse
import json
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader

from scripts.retrieval_archive import VisibleText
from scripts.sol_baseline import json_bytes

from .. import pilot
from ..__main__ import offline
from ..evidence import day, digest
from ..workflow import Task, first_request

DATA = Path(__file__).with_name("cross_domain")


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
                    "arm": arm,
                    "case_cap_usd": "0.25",
                    "source_mode": "public-web",
                    "first_request_sha256": digest(
                        json_bytes(first_request(task, arm))
                    ),
                }
            )
    if len(assignments) != 8 or len({(a["case"], a["arm"]) for a in assignments}) != 8:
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
        "maximum_usd": "2.00",
    }
    return {
        **summary,
        "registration": digest(json_bytes(summary)),
        "assignments": assignments,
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


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="action", required=True)
    commands.add_parser("prepare")
    commands.add_parser("verify").add_argument("cache", type=Path)
    args = cli.parse_args()
    offline()
    result = prepare() if args.action == "prepare" else verify_sources(args.cache)
    print(json_bytes(result).decode(), end="")
