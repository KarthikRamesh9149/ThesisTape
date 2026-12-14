"""Grade the four enrolled team-only public-web assignments using the primary pilot rubric."""

import argparse
import hmac
import json
import os
import tempfile
from pathlib import Path
from statistics import mean

from scripts.run_checkpoint import own_run, publish, sync_directory
from scripts.sol_baseline import json_bytes

from .. import batch, web_pilot
from ..__main__ import offline
from ..evidence import digest
from ..workflow import release
from .checks import HERE
from .scoring import score_sheets, validate_grades
from .transfer_grade import unique


def assemble(folder):
    """Authenticate with the frozen candidate's code, using recorded web receipts only."""
    plan = web_pilot.prepare()
    if not (folder / "registration.json").is_file():
        raise ValueError("Restore the registered web diagnostic before grading")
    with own_run(folder):
        web_pilot._registration(folder, plan)
        states, _ = web_pilot._inspection(folder, plan, web_pilot._started(folder))
        enrolled = [t["case"] for t in plan["assignments"]]
        if len(set(enrolled)) != 4 or [r["case"] for r in states] != enrolled:
            raise ValueError("All four registered rows must appear in order")
        stopped = False
        rows = {}
        for ticket, state in zip(plan["assignments"], states, strict=True):
            status = state["state"]
            if status not in {
                "complete",
                "qualified",
                "failed",
                "withheld",
                "unattempted",
            }:
                raise ValueError("The diagnostic is still in progress")
            if stopped != (status == "unattempted"):
                raise ValueError(
                    "Only unattempted assignments following the registered stop can be scored"
                )
            stopped = stopped or status in plan["stop_if_state"]
            memo = ""
            if status in {"complete", "qualified"}:
                session = batch._session(folder, ticket, batch.ExportSession)
                _, result = batch._restore(folder, ticket, session)
                if (result["state"], result["question"], result["cutoff"]) != (
                    status,
                    ticket["question"],
                    ticket["cutoff"],
                ):
                    raise ValueError("The report belongs to a different assignment")
                memo = release(result)
            rows[ticket["case"]] = {
                "question": ticket["question"],
                "cutoff": ticket["cutoff"],
                "memo": memo,
                "status": status,
                "cost_usd": state["estimated_cost_usd"],
            }
    return plan["registration"], rows


def blind(cohort, key):
    registration, rows = cohort
    if len(rows) != 4 or len(key) < 16:
        raise ValueError("Four enrolled cases and a private alias key are required")
    reports, allocation = {}, {}
    for case, row in rows.items():
        alias = hmac.digest(
            key, f"{registration}/{case}/team".encode(), "sha256"
        ).hex()[:20]
        reports[alias] = {k: row[k] for k in ("question", "cutoff", "memo")}
        allocation[alias] = {
            "case": case,
            "arm": "team",
            "status": row["status"],
            "cost_usd": row["cost_usd"],
        }
    return dict(sorted(reports.items())), allocation


def prepare(dest, cohort):
    if dest.exists():
        raise ValueError("Choose a fresh blind packet directory")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        stage = Path(temp) / "packet"
        private, reader = stage / "operator", stage / "reader"
        private.mkdir(parents=True, mode=0o700)
        reader.mkdir()
        key = os.urandom(32)
        reports, allocation = blind(cohort, key)
        publish(private / "blind.key", key)
        publish(private / "cohort.sha256", digest(json_bytes(cohort)).encode())
        publish(reader / "reports.json", json_bytes(reports))
        publish(reader / "sheet.json", json_bytes(score_sheets(reports, allocation)))
        publish(reader / "grading-guide.md", (HERE / "grading-guide.md").read_bytes())
        stage.rename(dest)
        sync_directory(dest.parent)


def score(dest, cohort, raw):
    private, reader = dest / "operator", dest / "reader"
    if (private / "cohort.sha256").read_bytes() != digest(json_bytes(cohort)).encode():
        raise ValueError("The verified registration or cohort changed since export")
    reports, allocation = blind(cohort, (private / "blind.key").read_bytes())
    if any(
        (reader / name).read_bytes() != expected
        for name, expected in (
            ("reports.json", json_bytes(reports)),
            ("sheet.json", json_bytes(score_sheets(reports, allocation))),
            ("grading-guide.md", (HERE / "grading-guide.md").read_bytes()),
        )
    ):
        raise ValueError("The reader packet has changed since export")
    grades = validate_grades(
        reports, allocation, json.loads(raw, object_pairs_hook=unique)
    )
    with own_run(private):
        seal = private / "signed-grades.json"
        if seal.exists() and seal.read_bytes() != raw:
            raise ValueError("A different grade sheet is already sealed")
        if not seal.exists():
            publish(seal, raw)
        outcomes = json.loads((HERE / "outcomes.json").read_bytes())
        rows = []
        for alias, (pre, forecast, direction) in grades.items():
            assignment = allocation[alias]
            hit = int(
                direction != "undetermined"
                and direction == outcomes[assignment["case"]][3]
            )
            rows.append(
                {
                    **assignment,
                    "pre": pre,
                    "forecast_quality": forecast,
                    "direction": direction,
                    "outcome_hit": hit,
                    "post": (forecast + hit) / 2,
                }
            )
        rows.sort(key=lambda r: r["case"])
        comparison = {
            "registration": cohort[0],
            "source_mode": "public-web",
            "official_score": False,
            "paired": False,
            "sealed_sha256": digest(raw),
            "enrolled": len(rows),
            "rows": rows,
            "means": {
                k: mean(r[k] for r in rows)
                for k in ("pre", "forecast_quality", "outcome_hit", "post")
            },
        }
        publish(private / "comparison.json", json_bytes(comparison))
        return comparison


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("prepare", "score"))
    parser.add_argument(
        "tranche", type=Path, help="Registered diagnostic checkpoint directory"
    )
    parser.add_argument("packet", type=Path)
    parser.add_argument("--graded-sheet", type=Path)
    a = parser.parse_args()
    offline()
    cohort = assemble(a.tranche)
    if a.step == "prepare":
        prepare(a.packet, cohort)
    elif a.graded_sheet:
        print(
            json.dumps(score(a.packet, cohort, a.graded_sheet.read_bytes()), indent=2)
        )
    else:
        parser.error("score requires --graded-sheet")


if __name__ == "__main__":
    main()
