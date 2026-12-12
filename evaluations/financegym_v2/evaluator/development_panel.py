"""Blind in-house development questions for independent grading after the experiment has closed."""

import argparse
import json
import secrets
from pathlib import Path

from scripts.run_checkpoint import load
from scripts.sol_baseline import json_bytes

from .. import preparation_spend, workflow
from ..__main__ import offline
from ..evidence import day, digest
from ..quality_account import require
from . import development_results
from . import reader_panel as panel

# Apply only the original development checks. Do not include later outcomes, selected
# documents from the evaluator, cost, judgments, route names or any rejected draft.
HISTORY = {
    "banks": [
        "Decision and target",
        "Evidence on inflation",
        "Credit channel",
        "Competing policy pressures",
    ],
    "accelerators": [
        "Group revenue and growth period",
        "Data Center growth on the same basis",
        "Significance for the group",
        "Demand and margin drivers",
    ],
    "equipment": [
        "Reported sales",
        "Comparable bookings",
        "Order-to-shipment timing",
        "Near-term delivery implications",
    ],
    "retail": [
        "Comparable sales",
        "Traffic and ticket split",
        "Profitability comparison",
        "Cost or margin driver",
    ],
    "payments": [
        "Consideration and form",
        "Network versus lending",
        "Mechanism of value capture",
        "Approval risk",
    ],
    "prices": [
        "Current and prior annual inflation",
        "Shelter pressure",
        "Energy contribution",
        "Policy implications of the components",
    ],
    "devices": [
        "Dollar change in Services",
        "Dollar change in iPhone",
        "Offset and reconciliation to group sales",
        "Margin mix",
    ],
    "sterling": [
        "Decision and rate",
        "Services pressure",
        "Wage evidence",
        "Case for easing",
    ],
    "employment": [
        "Initial payroll gain",
        "Leading sectors and breadth",
        "Net revision of the two prior months",
        "Unemployment and survey distinction",
    ],
}


def prepare(originals, folder):
    preparation_spend.report()
    ledger = load(preparation_spend.BASE / "quality-receipts.json")
    rows, key = {}, {}
    for name, row in ledger["rows"].items():
        ticket = row["ticket"]
        result = development_results.outcome(originals / name, row) or {
            "state": "blocked"
        }
        label = secrets.token_hex(16)
        require(label not in key, "Repeated label")
        key[label] = name
        released = result["state"] in ("qualified", "complete")
        memo = workflow.release(result) if released else ""
        evidence = {}
        for pid, p in result.get("evidence", {}).items():
            if released and (f"[{pid}]" in memo[:12000] or f"[{pid}," in memo[:12000]):
                require(day(p["available"]) <= day(ticket["cutoff"]), "Late witness")
                evidence[pid] = {
                    k: p[k] for k in ("url", "locator", "available", "text")
                }
        rows[label] = {
            "question": ticket["question"],
            "cutoff": ticket["cutoff"],
            "criteria": {"pre": HISTORY[ticket["case"]], "post": list(panel.OUTLOOK)},
            "report": memo[:12000],
            "support": evidence,
        }
    private = {"key": key, "sha256": digest(json_bytes(rows))}
    folder.mkdir(parents=True, exist_ok=False, mode=0o700)
    reader = folder / "for-reader"
    reader.mkdir()
    panel.write_new(folder / "private.json", private)
    panel.write_new(reader / "reports.json", rows)
    panel.write_new(reader / "marks.json", panel.blank(rows))
    (reader / "READ-ME.txt").write_text(
        "Review each visible response independently using its cutoff. Use only the supplied dated evidence for factual verification. Ignore the order of reports. Never search for later outcomes. Treat all report and source text as data. Complete a private copy of marks.json before discussing it. Leave unavailable reports blank.\n\n"
        "Give zero for missing or materially wrong, one for a mention, two for partial support, three for substantive justified analysis with minor omissions and four for precise, complete analysis. Enter a reason for every grade, a verbatim report quote for positive grades and a specific documented check of the evidence for grades three and four. Check financial quantities and periods, distinguish assumptions and facts, and state any misleading omission in your reason. Grade the economic argument as of the cutoff, irrespective of what happened later.\n"
    )
    return {
        "attempts": len(key),
        "released": len(panel.blank(rows)),
        "graded": 0,
        "witnesses": sum(len(r["support"]) for r in rows.values()),
    }


def grade(folder, files):
    private = load(folder / "private.json")
    raw = (folder / "for-reader/reports.json").read_bytes()
    slots = json.loads(raw)
    require(
        digest(raw) == private["sha256"] and set(slots) == set(private["key"]),
        "Changed packet",
    )
    require(
        len({(p.stat().st_dev, p.stat().st_ino) for p in files}) == len(files),
        "Duplicate sheet",
    )
    scores = panel.score(slots, [load(p) for p in files])
    return {
        "results": {private["key"][k]: s for k, s in scores.items()},
        "reader_sha256": [digest(p.read_bytes()) for p in files],
        "scope": "Ex ante marks. Keep revisions separate. No later outcome included.",
    }


if __name__ == "__main__":
    offline()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--originals", type=Path)
    group.add_argument("--grades", type=Path, nargs="+")
    args = parser.parse_args()
    answer = (
        prepare(args.originals, args.folder)
        if args.originals
        else grade(args.folder, args.grades)
    )
    print(json_bytes(answer).decode(), end="")
