"""Reconstruct the anonymous December comparisons from sealed, private results.

Only a coordinator should use this module. No paid run, re-review or draft
recovery belongs here. Each paired experiment tested a different revision.
"""

from collections import defaultdict

from scripts.sol_baseline import PROJECT_ROOT

from ... import comparison_spend, development_spend
from ...evidence import digest
from ...quality_account import pinned, require
from ...workflow import release
from ..reader_panel import OUTLOOK
from . import reader

KEY_SHA256 = "2bbddb75a40c5afa19ce33454636e3fc4416726e20c3b4b75aae87f3ffdbcbb8"
RUNS = PROJECT_ROOT / "runs/financegym-v2"
EXPERIMENTS = {
    "paired-check": (
        "TT-DEV-20261213-01",
        comparison_spend.REGISTRATION,
        comparison_spend.SEAL,
    ),
    "paired-retest": (
        "TT-DEV-20261213-02",
        *development_spend.STUDIES["paired-retest"][:2],
    ),
    "paired-confirmation": (
        "TT-DEV-20261213-03",
        *development_spend.STUDIES["paired-confirmation"][:2],
    ),
}


def reconstruct(folder, plan, record):
    """Keep every assigned slot, including the interruption without a final file."""
    require(
        plan["id"] == folder.name
        and plan["head"] == record["candidate"]
        and plan["workflow"] == record["workflow"]
        and plan["extra"] == reader.EXTRA
        and len(plan["assignments"]) == len(record["rows"]) == 4,
        "Changed comparison design",
    )
    rows = {}
    for spec, rec in zip(plan["assignments"], record["rows"], strict=True):
        case, arm = spec["case"], spec["arm"]
        slot = f"{case}/{arm}"
        require(slot == rec["slot"] and slot not in rows, "Changed assignment")
        row = rows[slot] = {
            "question": spec["question"],
            "cutoff": spec["cutoff"],
            "criteria": {"pre": plan["criteria"][case], "post": list(OUTLOOK)},
            "report": "",
            "support": {},
        }
        path = folder / arm / slot / "result.json"
        if rec["state"] == "interrupted":
            require(
                not rec.get("result_sha256")
                and not rec.get("reviewed_sha256")
                and not path.exists()
                and not path.is_symlink(),
                "Interrupted assignment gained a result",
            )
            continue
        result = pinned(path, rec["result_sha256"])
        require(
            result["state"] == rec["state"]
            and result["question"] == spec["question"]
            and result["cutoff"] == spec["cutoff"],
            "Result does not match the assignment",
        )
        if rec["state"] == "withheld":
            require(not rec.get("reviewed_sha256"), "Unexpected release")
            continue
        memo = release(result)
        require(digest(memo.encode()) == rec["reviewed_sha256"], "Wrong release")
        row["report"] = memo
        row["support"] = {
            ref[1]: {
                k: result["evidence"][ref[1]][k]
                for k in ("url", "available", "locator", "text")
            }
            for ref in reader.REFERENCE.finditer(memo)
        }
    return rows


def originals():
    development_spend.report()  # Reconcile the closed studies, including the interruption.
    rows = {}
    for study, (run, plan_hash, receipt_hash) in EXPERIMENTS.items():
        folder = RUNS / run
        plan = pinned(folder / "registration.json", plan_hash)
        records = pinned(development_spend.ROOT / study / "receipts.json", receipt_hash)
        require(records["registration"] == plan_hash, "Wrong receipt set")
        for slot, row in reconstruct(folder, plan, records).items():
            rows[f"{study}/{slot}"] = row
    return rows


def groups(ids):
    """Only group the two same-version assignments for a given route."""
    grouped = defaultdict(set)
    pairs = defaultdict(set)
    for label, name in ids.items():
        study, case, arm = name.split("/")
        require(study in EXPERIMENTS and arm in {"single", "adaptive"}, "Wrong cohort")
        key = f"{study}/{arm}"
        grouped[key].add(label)
        pairs[key].add(case)
    for study in EXPERIMENTS:
        left, right = (f"{study}/{arm}" for arm in ("single", "adaptive"))
        require(
            len(grouped[left]) == len(grouped[right]) == len(pairs[left]) == 2
            and pairs[left] == pairs[right],
            "Missing or unmatched pair",
        )
    return dict(grouped)


def verify(folder):
    meta = pinned(folder / "private.json", KEY_SHA256)
    rows = reader.verify(folder, originals())
    require(rows == meta["rows"], "Changed comparison book")
    return rows, groups(meta["ids"])
