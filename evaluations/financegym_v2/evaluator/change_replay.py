"""An offline falsification check on unchanged drafts and accurately dated workbook passages."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from scripts.sol_baseline import json_bytes

from .. import pilot, stats_nz
from .. import workflow as w
from ..__main__ import offline
from ..evidence import Passage, digest
from ..quality_account import pinned, require
from . import paired_development as paired
from .repair21.audit import draft, frozen

DRAFTS = "a1db82a72eb89740f12ff08608f7d367fe283312f472a6732838127e6091de96"
HISTORY = "d082cbcfcb90b9673807f22b303883307eb2b8b4435d3ce91c0e39ae73665c9a"


def trials(saved, records):
    # Only the evaluator can read the archived claims. No prompts or reports are regenerated.
    cloud = saved["cloud/adaptive"][-1]
    yield (
        "mixed",
        cloud,
        "orders fell",
        [
            ("orders fell", "orders rose"),
            ("revenue up", "revenue down"),
            ("year over year", "quarter over quarter"),
        ],
    )
    yield (
        "segments",
        cloud,
        "product revenue rose",
        [
            ("product revenue rose", "product revenue fell"),
            ("service revenue rose", "service revenue declined"),
            ("17%", "3%"),
            ("3%", "17%"),
            ("11.1 billion", "3.5 billion"),
            ("3.5 billion", "11.1 billion"),
        ],
    )
    yield (
        "rate",
        saved["monetary/adaptive"][-1],
        "raised the OCR",
        [
            ("raised", "cut"),
        ],
    )
    yield (
        "rate",
        saved["monetary/single"][-1],
        "raised the OCR",
        [
            ("raised", "lowered"),
        ],
    )
    # Use earlier, independently captured episodes to test the same faults.
    for name, family, target, flips in [
        (
            "challenge/adaptive/devices/adaptive",
            "revenue",
            "Worldwide Services revenue",
            [("rose by about", "fell by about")],
        ),
        (
            "challenge/adaptive/devices/adaptive",
            "revenue",
            "down {{P1|4 percent}}",
            [("down {{", "up {{"), ("year over year", "quarter over quarter")],
        ),
        (
            "challenge/single/employment/single",
            "payrolls",
            "Public payrolls rose",
            [
                ("70 thousand", "136 thousand"),
                ("136 thousand", "70 thousand"),
                ("rose by", "fell by"),
            ],
        ),
        (
            "discovery/adaptive/accelerators/adaptive",
            "mixed",
            "122%}} year over year, while",
            [
                ("year over year", "quarter over quarter"),
                ("total revenue rose", "total revenue declined"),
                ("Data Center revenue rose", "Data Center revenue fell"),
            ],
        ),
        (
            "discovery/team/banks/team",
            "rate",
            "25 basis points",
            [("raised", "lowered")],
        ),
        (
            "extension/single/retail/single",
            "margins",
            "operating margin rose",
            [("5.8 percent", "25.6 percent"), ("25.6 percent", "5.8 percent")],
        ),
        (
            "revision/adaptive/retail/adaptive",
            "revenue",
            "4.4%",
            [("sales fell", "sales rose")],
        ),
    ]:
        b = records[name]
        v = b["inputs"]["review.initial"]
        yield (
            family,
            {"task": v, "evidence": v["passages"], "draft": draft(b, 0).model_dump()},
            target,
            flips,
        )


def replay_material(saved, records):
    """Hash every rendered memo, claim, citation and error in a stable order."""
    hashes = []
    claims = 0

    def record(task, row, response):
        nonlocal claims
        memo, blocks, issues = w.assemble(
            w.Task(task["question"], task["cutoff"], task.get("comparison_rule")),
            {k: w.Need.model_validate(v) for k, v in row["needs"].items()},
            response,
            {
                k: Passage(**v)
                for k, v in (
                    row["evidence"] if "evidence" in row else row["passages"]
                ).items()
            },
            row["calculations"],
        )
        hashes.append(digest(json_bytes([memo, blocks, issues])))
        claims += sum(map(len, blocks.values()))

    for key in sorted(records):
        history = records[key]
        for i, stage in enumerate(("review.initial", "review.recheck")):
            if stage in history["inputs"]:
                prior = history["inputs"][stage]
                record(prior, prior, draft(history, i))
    require(len(hashes) == 51, "Missing historical draft")
    for key in sorted(saved):
        for row in saved[key]:
            record(row["task"], row, w.Draft.model_validate(row["draft"]))
    require(len(hashes) == 59, "Missing comparison draft")
    return {
        "drafts": len(hashes),
        "claims": claims,
        "render_sha256": digest(json_bytes(hashes)),
    }


def run(pair_path, earlier, workbooks):
    offline()
    saved = pinned(pair_path, DRAFTS)
    _, records = frozen(earlier)
    require(digest(json_bytes(records)) == HISTORY, "Changed development history")
    paired.verify(workbooks)
    counts = Counter()
    results = []

    def check(family, claim, task, evidence, changes):
        def accepted(c):
            try:
                w.compile_claim(c, task, evidence, {})
                return True
            except ValueError as exc:
                # Do not give credit for failing on an unrelated cause. The baseline
                # predates this exception type, so keep the evaluation importable there.
                require(type(exc).__name__ == "ChangeConflict", "Unrelated rejection")
                counts["conflict_" + exc.field] += 1
                return False

        counts["originals"] += 1
        counts["originals_accepted"] += int(accepted(claim))
        for before, after in changes:
            require(claim.text.count(before) == 1, "Ambiguous change")
            corrupt = claim.model_copy(
                update={"text": claim.text.replace(before, after)}
            )
            require(
                re.findall(r"\{\{.*?\}\}", corrupt.text)
                and corrupt.citations == claim.citations,
                "Invalid control",
            )
            rejected = not accepted(corrupt)
            counts["alterations"] += 1
            counts["alterations_rejected"] += int(rejected)
            results.append([family, counts["originals"], before, after, rejected])

    for family, row, needle, flips in trials(saved, records):
        task = row["task"]
        candidates = [
            c
            for a in row["draft"]["answers"]
            for c in a["claims"]
            if c["mode"] == "fact" and needle in c["text"]
        ]
        require(len(candidates) == 1, "Missing stored claim")
        check(
            family,
            w.Claim.model_validate(candidates[0]),
            w.Task(task["question"], task["cutoff"], task.get("comparison_rule")),
            row["evidence"],
            flips,
        )

    for row in pinned(paired.ROOT / "official-workbooks.json", paired.SOURCES):
        p = row["passage"]
        a, b = re.findall(r"[+-]?\d+\.\d+%", p["text"])
        if row["proof"]["series"] == stats_nz.CPI:
            family = "inflation"
            text = (
                "Quarterly CPI growth was {{P1|"
                + a
                + "}}. Annual CPI growth was {{P1|"
                + b
                + "}}."
            )
            changes = [(a, b), (b, a), ("Quarterly", "Annual"), ("Annual", "Monthly")]
        else:
            family = "retail"
            text = (
                "Retail sales volumes changed by {{P1|"
                + a
                + "}} and sales values by {{P1|"
                + b
                + "}}."
            )
            changes = [
                (a, b),
                (b, a),
                ("sales volumes", "sales values"),
                ("sales values", "sales volumes"),
            ]
        claim = w.Claim(
            mode="fact",
            text=text,
            citations=[w.core.Ref(passage="P1", quote=p["text"][:240])],
        )
        check(
            family,
            claim,
            w.Task(
                "Compare retail sales and inflation in New Zealand.", p["available"]
            ),
            {"P1": p},
            changes,
        )
    require(
        counts["originals"] == 15 and counts["alterations"] == 40, "Incomplete controls"
    )
    require(
        counts["originals_accepted"] == counts["originals"], "Lost a correct control"
    )
    return {
        "candidate": pilot.registration(),
        "rendered": replay_material(saved, records),
        "counts": dict(counts),
        "results": results,
        "scope": "Local comparison controls. No model calls, releases or independent grades.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("drafts", type=Path)
    parser.add_argument("earlier", type=Path)
    parser.add_argument("workbooks", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.drafts, args.earlier, args.workbooks), indent=2))
