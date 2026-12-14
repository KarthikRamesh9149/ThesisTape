"""Clean-checkout audit. Needs the pinned public questions, no operator journal or provider."""

import argparse
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.run_checkpoint import load
from scripts.sol_baseline import json_bytes

from .. import pilot, preparation_spend
from ..__main__ import offline
from ..evidence import digest
from . import development_results, rehearsal, task_inventory
from .rehearsal import require


def verify(questions):
    offline()
    p = preparation_spend.BASE
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        rehearsal.rehearsal(questions, folder)
        for filename in ("rehearsal.json", "replay.jsonl"):
            require(
                (folder / filename).read_bytes() == (p / filename).read_bytes(),
                f"Different {filename}",
            )
    plan = load(p / "rehearsal.json")
    require(plan["workflow_sha256"] == pilot.registration(), "Unregistered workflow")
    expected = task_inventory.inventory(questions)
    # JSON object keys for histogram buckets are strings on disk. Compare the
    # canonical export, including order and encoding, instead of Python key types.
    notes = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in expected)
    distribution = (
        json.dumps(task_inventory.summary(expected), indent=2, ensure_ascii=False)
        + "\n"
    )
    require(
        (p / "questions.jsonl").read_bytes() == notes.encode(), "Task analysis changed"
    )
    require(
        (p / "distribution.json").read_bytes() == distribution.encode(),
        "Task counts changed",
    )
    with (p / "leaderboard.csv").open() as source:
        entries = list(csv.DictReader(source))
    for tab, count in [("Current", 24), ("Previous", 26)]:
        group = [r for r in entries if r["tab"] == tab]
        require(
            [int(r["rank"]) for r in group] == list(range(1, count + 1)),
            "Rank mismatch",
        )
        require(
            len({r["system"] for r in group}) == count, "Repeated leaderboard system"
        )
    require(
        len(entries) == 50 and len({r["framework"] for r in entries}) == 12,
        "Missing public system",
    )
    grade = load(p / "filing-comparison.json")
    replay = load(p / "conformance.json")
    require(
        grade["candidate"]
        == plan["workflow_sha256"]
        == replay["filing_selection"]["candidate"],
        "Different reader",
    )
    require(
        grade["overall"] == replay["filing_selection"]["current"],
        "Different receiver study",
    )
    for key in ("all", "any", "all_text_witnesses", "pages", "chars"):
        require(
            sum(row["revised"][key] for row in grade["rows"])
            == grade["overall"]["revised"][key],
            "Inconsistent reading statistics",
        )
    require(
        replay["development"]
        == preparation_spend.report()
        == load(p / "budget.json")["preparation"],
        "Cost mismatch",
    )
    results = {
        "transitions": "378296af89b80dd90953ba55a4f3d42018a73817d0ae03bd1622123f77efd271",
        "quality-excerpts": "21c29630203d57d0cb15826041030a315249beaf1b90488a98511d1cd4aafa2d",
        "checks-repeated": "ffe108565326cdeced86d54a79315e899d456d1813562255c4d82c2b64eddcb0",
        "resolutions": "f364a4e99b977a5ce03a33d0c7614a4c8020679dfb1157cc9b4c20c5261991b2",
    }
    for name, expected in results.items():
        require(
            digest((p / (name + ".json")).read_bytes()) == expected,
            "Changed assessment evidence",
        )
    checks = development_results.evaluate(
        load(p / "quality-receipts.json"),
        load(p / "quality-excerpts.json"),
        load(p / "resolutions.json"),
    )
    require(checks == load(p / "development.json"), "Changed development grades")
    require(
        set(checks["attempts"])
        == set(load(p / "transitions.json"))
        == set(load(p / "checks-repeated.json")["slots"]),
        "Incomplete history",
    )
    gaps = {
        r["id"]
        for r in map(json.loads, (p / "replay.jsonl").read_bytes().splitlines())
        if not r["pool"]
    }
    supplement = load(p / "source-retry.json")
    require(
        {r["id"] for r in supplement["cases"]} == gaps
        and len(supplement["cases"]) == len(gaps),
        "Different source gaps",
    )
    require(
        all(c["trace"]["writer_passages"] for c in supplement["cases"]),
        "No recovered passage",
    )
    print(
        json_bytes(
            {
                "workflow": plan["workflow_sha256"],
                "identical_replay": plan["replay_sha256"],
                "inventory": digest((p / "questions.jsonl").read_bytes()),
                "empty_archive_pools": len(gaps),
                "board_rows": len(entries),
                "provider_calls": 0,
                "reviewed_slots": len(checks["attempts"]),
                "released": sum(x["released"] for x in checks["attempts"].values()),
                "useful": sum(x["useful"] for x in checks["attempts"].values()),
                "scope": "Reproduced rehearsal, task notes and spend. Checked consistency only for external measurements.",
            }
        ).decode(),
        end="",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("questions", type=Path)
    verify(parser.parse_args().questions)
