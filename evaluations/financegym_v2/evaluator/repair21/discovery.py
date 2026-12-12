"""Explicit opt-in to free public document reads. No model or benchmark driver."""

import argparse
import json
import os
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.research_desk_agent import Search
from scripts.sol_baseline import json_bytes

from ...dependencies import read_filing
from ...evidence import CACHE, Passage, digest, find_primary, select
from ...gateway import PublicGateway
from ...research_policy import admissible
from ...workflow import Task

PROBES = {
    "sports": (
        "What did the CMA decide on remittal about competition in JD Sports and Footasylum's merger and the remedy?",
        "2021-11-05",
        ["JD Sports", "Footasylum"],
    ),
    "markets": (
        "What did the CMA decide about Sainsbury's proposed merger with Asda and UK supermarket competition?",
        "2019-04-26",
        ["Sainsbury's", "Asda"],
    ),
    "fed": (
        "What target range did the Federal Reserve choose at its March 2023 FOMC monetary policy meeting?",
        "2023-03-23",
        ["Federal Reserve"],
    ),
    "prices": (
        "What drove headline consumer price inflation in Canada in May 2024, including gasoline?",
        "2024-06-26",
        ["Statistics Canada"],
    ),
    "issuer": (
        "What did Amazon.com report for first quarter 2024 earnings, net sales and AWS operating income compared with a year earlier?",
        "2024-05-06",
        ["Amazon.com"],
    ),
    "mpc": (
        "How did the Bank of England Monetary Policy Committee vote on Bank Rate at its August 2024 meeting?",
        "2024-08-02",
        ["Bank of England"],
    ),
}


def capture(root, name):
    question, cutoff, titles = PROBES[name]
    if any(t not in question and t != "Statistics Canada" for t in titles):
        raise ValueError("unexpected search seed")
    job = Search(
        query=question, titles=[t for t in titles if t in question], filing_terms=""
    )
    with TemporaryDirectory(dir=root) as d:
        gateway = PublicGateway(Task(question, cutoff), Path(d), CACHE)
        gateway.library = []  # deliberately remove the starter collection
        rows = gateway([job], cutoff)
        if any(not admissible(p, cutoff) for p in rows):
            raise ValueError("inadmissible discovery")
        body = json_bytes(
            {
                "query": [question, cutoff, job.model_dump()],
                "rows": [asdict(p) for p in rows],
                "health": gateway.health,
            }
        )
        with (root / (name + ".json")).open("xb") as out:
            out.write(body)
        print(name, len(rows), digest(body), flush=True)


def packet(rows, q, cutoff):
    rows = [p for p in rows if admissible(p, cutoff)]
    selected = select(rows, [q], cutoff)
    for p in find_primary(selected, rows, q, cutoff).values():
        if p not in selected.values():
            selected[f"P{len(selected) + 1}"] = p
    return list(read_filing(selected, rows, q, cutoff).values())


def saved(root, name):
    raw = (root / (name + ".json")).read_bytes()
    info = json.loads(raw)
    if info["query"][:2] != list(PROBES[name][:2]):
        raise ValueError("Changed query")
    rows = [
        Passage(**{**p, "page_views": tuple(p["page_views"])}) for p in info["rows"]
    ]
    return rows, info["health"], digest(raw)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--public-read", required=True, choices=PROBES)
    args = parser.parse_args()
    os.umask(0o077)
    args.root.mkdir(exist_ok=True, parents=True)
    capture(args.root, args.public_read)
