"""Check the closed comparison and optionally re-read the saved original workbooks."""

import argparse
import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from scripts.disney_hulu_case import read_saved_file

from .. import comparison_spend, stats_nz
from ..evidence import Passage, day, digest
from ..quality_account import pinned, require

ROOT = comparison_spend.DATA.parent
SOURCES = "f1a7344d6f6cca8eeee8e4a94367306cc2a1edb9e8d874a234eee4f97aaee551"
OPERATIONS = "829a0a9a46377cb75617ac744dad0e5bb4afc132573b59ca1d1f4bc9bffc588f"


def verify(workbooks=None):
    record = pinned(comparison_spend.DATA, comparison_spend.SEAL)
    spend = comparison_spend.reconcile(record)
    operations = pinned(ROOT / "operations.json", OPERATIONS)
    require(
        operations["engine"] == record["workflow"]
        and operations["estimated_usd"] == record["settled"]
        and operations["assigned"] == len(record["rows"])
        and operations["confirmed_generations"] == spend["confirmed_generations"],
        "Comparison totals differ",
    )
    releases = 0
    for run, row in zip(operations["rows"], record["rows"], strict=True):
        delivered = row["state"] in {"complete", "qualified"}
        require(
            run["slot"] == row["slot"]
            and run["state"] == row["state"]
            and run["passed_release"] is delivered
            and run["release_digest"] == row.get("reviewed_sha256")
            and run["generations"] == len(row["calls"])
            and sum(map(Decimal, run["by_stage_usd"].values())) == Decimal(row["cost"])
            and (
                0 < run["published_chars"] <= 12000
                if delivered
                else run["published_chars"] == 0
            ),
            "Assignment changed",
        )
        releases += int(delivered)
    require(releases == operations["release_count"], "Release count changed")
    rows = pinned(ROOT / "official-workbooks.json", SOURCES)
    require(
        len({(r["proof"]["period"], r["proof"]["series"]) for r in rows}) == 4,
        "Missing reference edition",
    )
    verified = 0
    if workbooks is not None:
        for entry in rows:
            source = entry["proof"]
            sha = source["sha256"]
            raw = read_saved_file(workbooks / f"stats-nz-{sha}.xlsx")
            require(digest(raw) == sha, "Workbook hash mismatch")
            args = (raw, source["series"], day(source["period"]), source["url"])
            issued = day(entry["accepted_on"])
            require(
                stats_nz.extract(*args, issued) == Passage(**entry["passage"]),
                "Different table extraction",
            )
            try:
                stats_nz.extract(*args, issued - timedelta(days=1))
            except ValueError:
                verified += 1
            else:
                raise ValueError("Published after cutoff")
    return {
        **spend,
        "assigned": len(record["rows"]),
        "released": releases,
        "original_workbooks_verified": verified if workbooks is not None else None,
        "scope": "Closed development comparison only. No independent or official grade.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workbooks", type=Path)
    print(json.dumps(verify(parser.parse_args().workbooks), indent=2))
