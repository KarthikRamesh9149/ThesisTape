"""Reproduce the Nintendo operating-margin check from two hash-pinned original PDFs."""

import argparse
import itertools
import re
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from scripts.research_desk_agent import Ref
from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes

from .. import calculations, evidence, workflow
from ..__main__ import offline

ROWS = {
    "nintendo-h1-forecast": r"Modified forecast \(B\) (?P<sales>[\d,]+) (?P<profit>[\d,]+)",
    "nintendo-h1-material": r"(?P<sales>[\d,.]+) billion yen in net sales and (?P<profit>[\d,.]+) billion yen in operating profit",
}


def measure(cache):
    offline()
    task = workflow.Task(
        "What operating profit margin did Nintendo forecast for its fiscal year ending March 2025?",
        "2024-11-05",
    )
    passages, figures, manifest = {}, {}, {}
    for row in evidence.editions():
        if row["id"] not in ROWS:
            continue
        raw = (cache / (row["sha256"] + ".pdf")).read_bytes()
        for passage in evidence.pdf_passages(row, raw):
            match = re.search(ROWS[row["id"]], passage.text)
            if match:
                pid = f"P{len(passages) + 1}"
                passages[pid] = passage
                figures[pid] = {**match.groupdict(), "quote": match[0]}
                manifest[pid] = {
                    "source": passage.url,
                    "sha256": row["sha256"],
                    "available": passage.available,
                }
                break
    if len(passages) != 2:
        raise ValueError("Expected both registered forecast rows")
    packet = {k: p.public() for k, p in passages.items()}
    receipts = []
    for numerator, denominator in itertools.product(passages, repeat=2):
        plan = calculations.Plan(
            operations=[
                {
                    "metric": "Operating profit margin",
                    "operator": "ratio_percent",
                    "unit": "percent",
                    "left": numerator + ":" + figures[numerator]["profit"],
                    "right": denominator + ":" + figures[denominator]["sales"],
                }
            ]
        )
        values, errors = calculations.compile_plan(plan.operations, packet, None)
        if errors or Decimal(values["C1"]["value"]) != Decimal("28.125"):
            raise ValueError(f"Incorrect checked margin for {numerator}/{denominator}")
        refs = [
            Ref(passage=k, quote=figures[k]["quote"])
            for k in dict.fromkeys((numerator, denominator))
        ]
        claim = workflow.Claim(
            mode="fact",
            text="Nintendo’s revised forecast implies an operating profit margin of {{C1}}%.",
            citations=refs,
        )
        draft = workflow.Draft(
            answers=[workflow.Answer(need="R1", claims=[claim])], outlook=None
        )
        memo, _, problems = workflow.assemble(
            task,
            {"R1": SimpleNamespace(anchor="", question=task.question)},
            draft,
            passages,
            values,
        )
        if (
            problems.get("R1")
            or "28.125%" not in memo
            or "## Checked calculations" not in memo
        ):
            raise ValueError("Checked result failed to reach the memo")
        receipts.append(values["C1"])
    return {"sources": manifest, "calculations": receipts, "model_api_calls": 0}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=evidence.CACHE)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    publish(a.output, json_bytes(measure(a.cache)))


if __name__ == "__main__":
    main()
