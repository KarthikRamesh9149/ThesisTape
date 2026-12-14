"""Replay the two paid, previously withheld public-web cases and check the repaired stages offline."""

import argparse
import io
import json
import subprocess
import sys
import tarfile
import tempfile
from decimal import Decimal
from pathlib import Path

from scripts.disney_hulu_case import CaseError, read_saved_file
from scripts.run_checkpoint import load
from scripts.sol_baseline import json_bytes

from .. import checkpoint, pilot, test_spend
from ..__main__ import offline
from ..evidence import ROOT, digest
from . import web_holdout_study

# These are the second (open-web) Berkshire attempt and original chip attempt, both withheld.
CASES = (
    (
        "berkshire-2024q2",
        "web-0e7bc6e54e1a8be44a392c1db5d10bd9b198eeb8d19e084b82a242553e684c23-pilot",
        "a35280e02955a25d04141a5e0de5cd3f81fcbbe4",
        "a73451bcfc38a30f165781c5f50c8d1fdb9914d4e1eea121734a28aba907fa55",
    ),
    (
        "chip-tariff",
        "unseeded-pilot",
        "34c1b8df66a3f745bddb85e14d11688ad452adda",
        "22bec59366f82403530aa1931414d10d490753f086cf0560c46eb3dc0f2d3c9d",
    ),
)


def prepare():
    originals = [
        *load(ROOT / "pilot-cases.json"),
        *web_holdout_study.locked("questions.json"),
    ]
    rows = []
    for case, _, revision, key in CASES:
        (question,) = [q for q in originals if q["id"] == case]
        rows.append(
            {
                "case": case,
                "arm": "team",
                "source_mode": "public-web",
                "question": question["question"],
                "cutoff": question["cutoff"],
                "original_revision": revision,
                "original_checkpoint_sha256": key,
            }
        )
    inputs = [
        Path(__file__),
        Path(__file__).with_name("berkshire_regression.py"),
        Path(__file__).with_name("notice_reselection.py"),
    ]
    plan = {
        "scope": "Two previously seen, withheld cases. Stage-level regression checks only.",
        "provider_calls": 0,
        "maximum_usd": "0",
        "fresh_run_design": {
            "order": [row["case"] for row in rows],
            "seeded_editions": 0,
            "cap_usd_per_case": "0.25",
            "max_usd_for_both": "0.50",
            "stop_on_first": ["failed", "withheld"],
            "funding": "Under the shared $4 test ceiling and confirmed remaining project credits.",
            "admission": "One dispatch per registered workflow and case. Reject a missing or changed admission journal or sealed receipt.",
            "grading": "Use only the original question and cutoff as agent input. Both historical withheld scores stay at zero.",
            "status": "Design only. This evaluator has no paid dispatch path.",
        },
        "workflow_sha256": pilot.registration(),
        "evaluator_sha256": {p.name: digest(read_saved_file(p)) for p in inputs},
        "assignments": rows,
    }
    return {**plan, "registration": digest(json_bytes(plan))}


_FROZEN_REPLAY = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from evaluations.financegym_v2.__main__ import offline
offline()
from evaluations.financegym_v2 import checkpoint
from evaluations.financegym_v2.web_session import WebSession
from evaluations.financegym_v2.workflow import Task
from scripts.run_checkpoint import load
folder = Path(sys.argv[2])
record = load(folder / 'run.json')
ticket = record['ticket']
result = checkpoint.terminal_result(folder, record)
task = Task(ticket['question'], ticket['cutoff'])
session = WebSession(task, folder.parent / 'web-team')
checkpoint.replay(record, session, result)
print(len(record['calls']))
"""


def frozen_replay(folder, revision):
    archive = subprocess.check_output(
        ["git", "archive", revision, "scripts", "evaluations/financegym_v2"],
        cwd=ROOT.parents[1],
    )
    with tempfile.TemporaryDirectory() as temp:
        with tarfile.open(fileobj=io.BytesIO(archive)) as tree:
            tree.extractall(temp, filter="data")
        count = subprocess.check_output(
            [sys.executable, "-IB", "-c", _FROZEN_REPLAY, temp, str(folder.resolve())],
            cwd=temp,
        )
    return int(count)


def inspect(row, tranche, root, archive):
    folder = root / "nov26" / tranche / row["case"] / "team"
    key, actual = test_spend._charge(folder, root)
    if key != row["original_checkpoint_sha256"] or actual != test_spend._archived(
        archive
    ).get(key):
        raise CaseError("Historical private checkpoint differs from the sealed charge")
    record = load(folder / "run.json")
    ticket = record["ticket"]
    if any(
        row[field] != ticket[field]
        for field in ("case", "arm", "source_mode", "question", "cutoff")
    ):
        raise CaseError("Historical task differs from the registered regression")
    result = checkpoint.terminal_result(folder, record)
    if result["state"] != "withheld" or not actual["calls"]:
        raise CaseError("Expected a billed, withheld historical assignment")
    for fingerprint, sha in record["web_receipts"].items():
        raw = read_saved_file(folder.parent / "web-team" / (fingerprint + ".json"))
        if (
            digest(raw) != sha
            or digest(json_bytes(json.loads(raw)["request"])) != fingerprint
        ):
            raise CaseError("Historical web receipt differs from its sealed request")
    replayed = frozen_replay(folder, row["original_revision"])
    if replayed != actual["calls"]:
        raise CaseError("Frozen workflow did not replay the original calls")
    return {
        "case": row["case"],
        "original_state": result["state"],
        "original_released": False,
        "original_withheld_score": 0,
        "original_settled_usd": actual["settled"],
        "original_calls_replayed": replayed,
        "web_receipts_verified": len(record["web_receipts"]),
        "original_checkpoint_digest": actual["evidence_sha256"],
    }


def audit(root=test_spend.RUNS, archive=test_spend.ARCHIVE):
    from . import berkshire_regression, notice_reselection

    plan = prepare()
    rows = []
    for row, (_, tranche, _, _) in zip(plan["assignments"], CASES, strict=True):
        history = inspect(row, tranche, root, archive)
        if row["case"] == "berkshire-2024q2":
            checks = berkshire_regression.audit(root, archive)
        else:
            checks = notice_reselection.compare(
                root / "nov26" / tranche / row["case"], root / "nov26/notice-originals"
            )
        rows.append({**history, "checks": checks})
    return {
        "registration": plan["registration"],
        "new_provider_calls": 0,
        "new_spend_usd": "0",
        "historical_spend_usd": str(
            sum(Decimal(r["original_settled_usd"]) for r in rows)
        ),
        "cases": rows,
        "new_reports_released": 0,
        "original_scores_changed": False,
    }


if __name__ == "__main__":
    offline()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "audit"))
    args = parser.parse_args()
    sys.stdout.buffer.write(
        json_bytes(prepare() if args.action == "prepare" else audit())
    )
