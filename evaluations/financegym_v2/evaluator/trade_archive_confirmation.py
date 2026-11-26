"""Score which asked-for facts reached selection on two frozen public-policy questions."""

import argparse
import json
import re
from pathlib import Path

from scripts.disney_hulu_case import read_saved_file
from scripts.sol_baseline import json_bytes

from .. import trade_fact_sheets as sheets
from ..__main__ import offline
from ..evidence import ROOT, Passage, day, digest, find_primary, select
from ..workflow import Task, core
from .trade_archive_study import Transport, gateway_selection, gateway_trial, run

PROTOCOLS = {
    "copper": "trade-archive-confirmation.json",
    "automobiles": "trade-auto-confirmation.json",
}
FIRST_LOOK = {
    "copper": (
        "d0ea2a5",
        "trade-copper-full-web-v1",
        "88fde2dc532578c292e2aa924fa25650745f683aceeb8417fd114279d0c78a64",
    ),
    "automobiles": (
        "8c7585e",
        "trade-auto-full-web-v1",
        "4898ee8eca702996b5d37127fec1d74e81cdcc0181c80a1d54e0754c0aa430f7",
    ),
}
# Evaluator-only witnesses. The gateway completes and seals its search before grading.
CRITERIA = {
    "copper": (
        (
            "covered products and rate",
            [
                r"50% tariffs on imports of semi-finished copper products.{0,160}copper-intensive derivative products"
            ],
        ),
        ("effective date", [r"effective August 1"]),
        (
            "raw inputs and decision on refined copper",
            [
                r"copper ores, concentrates.{0,100}not subject to",
                r"determine whether imposing a phased universal import duty on refined copper",
            ],
        ),
    ),
    "automobiles": (
        (
            "additional automobile duty",
            [r"25(?:%| percent) tariff.{0,90}(?:passenger vehicles|automobiles)"],
        ),
        (
            "vehicle date and parts timing",
            [
                r"April 3,? 2025,? for automobiles",
                r"date specified in the Federal Register for automobile parts, but no later than May 3,? 2025",
            ],
        ),
        (
            "treatment of qualifying vehicles and parts",
            [
                r"certify their U\.S\. content.{0,130}only apply to the value of their non-U\.S\. content",
                r"USMCA-compliant automobile parts will remain tariff-free until.{0,200}process to apply tariffs to their non-U\.S\. content",
            ],
        ),
    ),
}


def grade(case, passages, cutoff):
    rows = [
        p
        for p in passages
        if p.publisher in {"www.whitehouse.gov", "www.govinfo.gov"}
        and day(p.available) <= day(cutoff)
    ]
    facts = []
    for label, patterns in CRITERIA[case]:
        sources = []
        for pattern in patterns:
            hits = sorted(
                (len(p.text), p.url, digest(p.text.encode()))
                for p in rows
                if re.search(pattern, p.text, re.IGNORECASE)
            )
            sources.append(
                {"url": hits[0][1], "passage_sha256": hits[0][2]} if hits else None
            )
        facts.append(
            {"criterion": label, "complete": all(sources), "witnesses": sources}
        )
    return facts


def check(case, directory, *, live=False, sheet_only=False, baseline=False):
    protocol = ROOT / "evaluator" / PROTOCOLS[case]
    raw = protocol.read_bytes()
    question = json.loads(raw)
    t = Task(question["question"], question["cutoff"])
    if sheet_only:
        transport = Transport(directory, live)
        pool, _, errors = sheets.search(t.question, t.cutoff, transport)
        if errors:
            raise ValueError(f"Incomplete source-reader lookup: {errors}")
        first = select(pool, [t.question], t.cutoff)
        selected = [
            *first.values(),
            *find_primary(first, pool, t.question, t.cutoff).values(),
        ]
        receipts = transport.requests
    else:
        job = core.Search(query=t.question, titles=[], filing_terms="")
        pool, selected, receipts = gateway_selection(directory, t, job, live)
        if baseline:
            frozen = read_saved_file(directory / "selection.json")
            if digest(frozen) != FIRST_LOOK[case][2]:
                raise ValueError("The first selection changed")
            selected = [Passage(**row) for row in json.loads(frozen)]
            if not set(selected) <= set(pool):
                raise ValueError("The first selection contains an unregistered passage")
    return {
        "case": case,
        "question": t.question,
        "cutoff": t.cutoff,
        "protocol_sha256": digest(raw),
        "mode": "scoped source reader"
        if sheet_only
        else "question-only public web gateway",
        "search_receipts": receipts,
        "pool_size": len(pool),
        "selected_size": len(selected),
        "selected_sha256": digest(json_bytes([p.public() for p in selected])),
        "checked": grade(case, selected, t.cutoff),
        "model_calls": 0,
    }


def audit(root):
    from ..pilot import registration

    root = root.resolve()
    cases = {}
    for case, (revision, directory, _) in FIRST_LOOK.items():
        name = "auto" if case == "automobiles" else case
        cases[case] = {
            "first_reader_commit": revision,
            "first_question_only_search": check(case, root / directory, baseline=True),
            "current_question_only_search": check(
                case, root / f"trade-release-{name}-web"
            ),
        }
    return {
        "scope": "The first looks used questions frozen before source lookup. Both later searches are development retests. All measures record whether primary evidence reached selection. No new memo or forecast was graded.",
        "workflow_sha256": registration(),
        "historical_assignment_and_controls": run(
            root / "trade-archive-transport-v2",
            event_dir=root / "unseeded-pilot/chip-tariff",
            pdf_dir=root / "notice-originals",
        ),
        "question_only_semiconductors": gateway_trial(
            root / "trade-release-chip-web", False
        ),
        "confirmation_events": cases,
        "model_calls": 0,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("case", choices=[*PROTOCOLS, "audit"])
    cli.add_argument("directory", type=Path)
    cli.add_argument("--live", action="store_true")
    cli.add_argument("--sheet-only", action="store_true")
    args = cli.parse_args()
    if args.case == "audit" and (args.live or args.sheet_only):
        cli.error(
            "The combined audit replays the recorded first and final searches offline."
        )
    if not args.live:
        offline()
    result = (
        audit(args.directory)
        if args.case == "audit"
        else check(
            args.case, args.directory, live=args.live, sheet_only=args.sheet_only
        )
    )
    print(json_bytes(result).decode(), end="")
