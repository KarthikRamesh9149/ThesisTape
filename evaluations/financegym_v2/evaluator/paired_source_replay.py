"""Replay original public searches and compare evidence before and after first-party retrieval."""

import argparse
import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.research_desk_agent import Search
from scripts.run_checkpoint import read_saved_file
from scripts.sol_baseline import json_bytes
from scripts.temporal_web import PublicHttp

from .. import cma_documents, test_spend
from ..__main__ import offline
from ..evidence import CACHE, digest, find_primary, publisher_bytes, select
from ..gateway import PublicGateway
from ..web_session import restore_passages
from ..workflow import Task

CASES = {"coffee-demand-2024": "single", "design-merger-2023": "team"}
LIVE_REQUESTS = {"coffee-demand-2024": ("R1", "R2"), "design-merger-2023": ("R2", "R3")}
WITNESSES = {
    "coffee-demand-2024": {
        "global traffic and ticket": (
            "6% decrease in comparable transactions",
            "2% increase in average ticket",
        ),
        "North America traffic and ticket": (
            "7% decrease in comparable transactions",
            "4% increase in average ticket",
        ),
    },
    "design-merger-2023": {
        "two structural remedies actually under consideration": (
            "prohibition of the merger",
            "divestiture of overlapping operations",
        ),
        "existing product-design rivalry": (
            "close competitor",
            "competitive constraint",
        ),
        "remedies consultation date": (
            "comments on possible remedies",
            "12 december 2023",
        ),
    },
}


def selected(pool, jobs, q, cutoff):
    ranked = select(pool, list(jobs), cutoff)
    return list(ranked.values()) + list(find_primary(ranked, pool, q, cutoff).values())


def matches(rows, case):
    return {
        label: next(
            (
                p.url
                for p in rows
                if p.kind in {"publisher_pdf", "sec_filing"}
                and all(term in p.text.casefold() for term in terms)
            ),
            None,
        )
        for label, terms in WITNESSES[case].items()
    }


def paid_assignment(case, arm):
    root = test_spend.RUNS
    folder = root / "nov26/paired-transfer-pilot" / (case + "-" + arm) / arm
    key, charge = test_spend._charge(folder, root)
    if test_spend._archived(test_spend.ARCHIVE).get(key) != charge:
        raise ValueError("Unrecognized paid checkpoint")
    return folder, json.loads(read_saved_file(folder / "result.json"))


def live_discovery(directory):
    """Repeat the four original searches on today's public endpoints with empty search caches."""
    directory.mkdir(exist_ok=True, parents=True)
    results = {}
    for case, arm in CASES.items():
        _, original = paid_assignment(case, arm)
        question, cutoff = original["question"], original["cutoff"]
        jobs = [
            Search(**original["needs"][key]["search"]) for key in LIVE_REQUESTS[case]
        ]
        with TemporaryDirectory(dir=directory) as clean:
            gateway = PublicGateway(Task(question, cutoff), Path(clean), CACHE)
            pool = gateway(jobs, cutoff)
            rows = selected(pool, [j.query for j in jobs], question, cutoff)
        if any(p.available > cutoff for p in [*pool, *rows]):
            raise ValueError("Post-cutoff evidence reached the search probe")
        results[case] = {
            "cutoff": cutoff,
            "queries": [j.query for j in jobs],
            "candidates": len(pool),
            "selected": len(rows),
            "matches": matches(rows, case),
            "source_health": gateway.health,
        }
    return {
        "method": "Fresh public gateway search from the original paid planner requests for the two withheld reports. No initial case URL, saved search results or evaluator witnesses supplied to the gateway. Witnesses checked after source selection.",
        "additional_model_calls": 0,
        "cases": results,
    }


def capture(cache, download):
    def http(url, *, max_bytes):
        key = digest(url.encode())
        path = cache / (key + ".raw")
        if not path.is_file() and download:
            if url.startswith(
                ("https://www.sec.gov/Archives/", "https://data.sec.gov/")
            ):
                time.sleep(0.2)
                accept = "text/html" if "/Archives/" in url else "application/json"
                raw = publisher_bytes(url, max_bytes=max_bytes, accept=accept)
            else:
                raw = PublicHttp()(url, max_bytes=max_bytes)
            cache.mkdir(exist_ok=True, parents=True)
            path.write_bytes(raw)
            path.with_suffix(".url").write_text(url)
        if (
            path.with_suffix(".url").read_text() != url
            or path.stat().st_size > max_bytes
        ):
            raise ValueError("Response cache does not match the public request")
        return path.read_bytes()

    results = {}
    for case, arm in CASES.items():
        path, original = paid_assignment(case, arm)
        run = json.loads(read_saved_file(path / "run.json"))
        q, cutoff = original["question"], original["cutoff"]
        jobs = {
            n["search"]["query"]: Search(**n["search"])
            for n in original["needs"].values()
        }
        before = None
        for name, checksum in run["web_receipts"].items():
            raw = read_saved_file(path.parent / ("web-" + arm) / (name + ".json"))
            if digest(raw) != checksum:
                raise ValueError("Original search receipt changed")
            envelope = json.loads(raw)
            req = envelope["request"]
            if req["max_date"] == cutoff and req["jobs"] == [
                j.model_dump() for j in jobs.values()
            ]:
                before = restore_passages(envelope, cutoff)
                break
        if before is None:
            raise ValueError("Could not identify the frozen initial search request")
        if case == "coffee-demand-2024":
            gateway = PublicGateway(Task(q, cutoff), cache, cache, http=http)
            additional = [
                p
                for job in jobs.values()
                for p in gateway._quarterly_filing(job, cutoff)
            ]
            errors = {
                k: v for h in gateway.health for k, v in h.get("failures", {}).items()
            }
        else:
            additional, errors = cma_documents.documents(before, q, cutoff, http, {})
        results[case] = {
            "original_search_receipt_sha256": checksum,
            "original_candidates": len(before),
            "added_primary_editions": sorted({p.edition for p in additional}),
            "cutoff": cutoff,
            "question": q,
            "before": matches(selected(before, jobs, q, cutoff), case),
            "after": matches(selected(before + additional, jobs, q, cutoff), case),
            "errors": errors,
        }
    return {
        "method": "Same paid planner searches and original candidate pool. Compare the selected evidence and targeted primary-source reading before and after adding dated originals. Match both registered facts or phrases in one original-source passage. No regenerated reports.",
        "additional_model_calls": 0,
        "official_score": False,
        "cases": results,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cache", type=Path)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument(
        "--fetch", action="store_true", help="Fetch dated originals for the replay."
    )
    mode.add_argument(
        "--live-discovery",
        action="store_true",
        help="Repeat the original planner searches through the public gateway.",
    )
    args = cli.parse_args()
    if not (args.fetch or args.live_discovery):
        offline()
    result = (
        live_discovery(args.cache)
        if args.live_discovery
        else capture(args.cache, args.fetch)
    )
    print(json_bytes(result).decode(), end="")
