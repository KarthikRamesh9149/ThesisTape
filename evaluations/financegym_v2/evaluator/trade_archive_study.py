"""Check source discovery using historical releases; stop before asking a model to write."""

import argparse
import json
import re
from functools import cache
from pathlib import Path

from scripts.disney_hulu_case import read_saved_file
from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes

from .. import trade_fact_sheets as sheets
from ..evidence import ROOT, day, digest, find_primary, select
from . import notice_reselection as notices

CONTROL = (
    (
        "steel-review",
        "2024-04-21",
        "What US changes to tariffs on Chinese steel and aluminum did the administration request in April 2024, and what was the existing average tariff?",
        (
            r"consider tripling the existing 301 tariff rate on Chinese steel and aluminum",
            r"current average tariff on certain steel and aluminum products is 7\.5%",
        ),
    ),
    (
        "north-america",
        "2025-02-03",
        "Under the US February 2025 tariff announcement, what additional rates were announced for imports from Canada, Mexico and China, and what rate was specified for Canadian energy?",
        (
            r"25% additional tariff on imports from Canada and Mexico and a 10% additional tariff on imports from China",
            r"Energy resources from Canada will have a lower 10% tariff",
        ),
    ),
    (
        "steel-effective-date",
        "2025-06-05",
        "Under the US June 2025 steel and aluminum tariffs, what change in rate took effect when, and how were imports from the United Kingdom treated?",
        (
            r"steel and aluminum imports from 25% to 50%.*?June 4, 2025",
            r"steel and aluminum imports from the United Kingdom will remain at 25%",
        ),
    ),
)


class Transport:
    """Keep the exact request, byte limits and response hashes for both index and archive."""

    def __init__(self, directory, fetch):
        self.directory = directory
        self.index = directory / "requests.json"
        self.responses = (
            json.loads(read_saved_file(self.index)) if self.index.is_file() else {}
        )
        self.fetch = fetch
        self.requests = {}

    def __call__(self, url, *, max_bytes):
        if url in self.responses:
            checksum = self.responses[url]
            if not re.fullmatch("[a-f0-9]{64}", checksum):
                raise ValueError("Invalid archive response fingerprint")
            raw = read_saved_file(self.directory / checksum)
            if digest(raw) != checksum:
                raise ValueError("Changed archive transport bytes")
        elif self.fetch:
            raw = sheets.fetch(url, max_bytes=max_bytes)
            checksum = digest(raw)
            self.directory.mkdir(parents=True, exist_ok=True)
            publish(self.directory / checksum, raw)
            self.responses[url] = checksum
            publish(self.index, json_bytes(self.responses))
        else:
            raise RuntimeError("Missing original response for " + url)
        if len(raw) > max_bytes:
            raise ValueError("Archive response exceeded its original request limit")
        self.requests[url] = checksum
        return raw


def matches(passages, patterns):
    result = []
    for pattern in patterns:
        choices = sorted(
            (len(p.text), p.url, m[0])
            for p in passages
            if (m := re.search(pattern, p.text, re.IGNORECASE))
        )
        result.append(
            {"url": choices[0][1], "witness": choices[0][2]} if choices else None
        )
    return result


def run(directory, fetch=False, *, event_dir=None, pdf_dir=None):
    from .. import test_spend

    transport = Transport(directory, fetch)
    cases = []

    @cache
    def read(question, cutoff):
        rows, _, errors = sheets.search(question, cutoff, transport)
        if errors:
            raise ValueError(f"Incomplete archive lookup: {errors}")
        for p in rows:
            if day(p.available) > day(cutoff):
                raise ValueError("Ineligible source entered the evidence pool")
        return rows

    for case, cutoff, question, patterns in CONTROL:
        pool = read(question, cutoff)
        first = select(pool, [question], cutoff)
        context = [
            *first.values(),
            *find_primary(first, pool, question, cutoff).values(),
        ]
        cases.append(
            {
                "case": case,
                "question": question,
                "cutoff": cutoff,
                "witnesses": matches(context, patterns),
                "capture_days": sorted({p.available for p in context}),
            }
        )
    root = test_spend.RUNS / "nov26"
    event = event_dir or root / "unseeded-pilot/chip-tariff"
    pdfs = pdf_dir or root / "notice-originals"
    key, charge = test_spend._charge(event / "team", test_spend.RUNS)
    if test_spend._archived(test_spend.ARCHIVE).get(key) != charge:
        raise ValueError("Original paid assignment differs from its sealed receipts")
    run, result, requests, government, packet = notices.research_packet(
        event, pdfs, search_supplement=read
    )
    existing = json.loads(notices.RECORD.read_bytes())
    if (
        existing["original"]["result_sha256"] != run["result_sha256"]
        or existing["search_receipts"] != requests
    ):
        raise ValueError("The baseline and candidate use different original searches")
    eligible = [(pid, p) for pid, p in packet.items() if p["publisher"] == sheets.HOST]
    explicit = next(
        (
            {"id": pid, "url": p["url"], "witness": m[0]}
            for pid, p in eligible
            if (m := notices.BASELINE.search(p["text"]))
        ),
        None,
    )
    original_claims = {
        name: next(
            (
                pid
                for pid, p in packet.items()
                if p["edition"] in government
                and re.search(pattern, p["text"], re.IGNORECASE)
            ),
            None,
        )
        for name, pattern in notices.WITNESSES.items()
    }
    return {
        "scope": "Original withheld semiconductor assignment with its two recorded worklists, plus three targeted policy-source controls. The controls exercise date-bounded discovery and selection. All findings are checked after selection. No reports are generated or graded.",
        "chip": {
            "original_state": result["state"],
            "assignment_sha256": key,
            "search_receipts": requests,
            "prior_rate_pair_in_previous_packet": existing["candidate"][
                "explicit_from_25_to_50_witness"
            ],
            "prior_and_proposed_rates_in_new_packet": explicit,
            "previous_government_witnesses_in_new_packet": original_claims,
            "new_packet_sha256": digest(json_bytes(packet)),
            "new_source_capture_days": sorted({p["available"] for _, p in eligible}),
        },
        "controls": cases,
        "transport_responses": dict(sorted(transport.requests.items())),
        "model_calls": 0,
        "official_score": False,
    }


def gateway_selection(directory, task, job, live):
    from ..web_session import WebSession

    session = WebSession(task, directory)
    journal = directory / "free-archive-trial.json"
    if live:
        if directory.exists() and any(directory.iterdir()):
            raise ValueError("A fresh public-web trial requires an empty destination")
        directory.mkdir(parents=True, exist_ok=True)
        record = {"ticket": task.public(), "corpus_sha256": session.policy}
        rows = session.bind(record, lambda: publish(journal, json_bytes(record)))(
            [job], task.cutoff
        )
        if rows != session.bind(record)([job], task.cutoff):
            raise ValueError("Saved web search did not restore the original evidence")
    else:
        record = json.loads(read_saved_file(journal))
        rows = session.bind(record)([job], task.cutoff)
    ranked = select(rows, [job.query, task.question], task.cutoff)
    selected = [
        *ranked.values(),
        *find_primary(ranked, rows, task.question, task.cutoff).values(),
    ]
    return rows, selected, record["web_receipts"]


def gateway_trial(directory, live):
    from ..workflow import Task, core

    question = next(
        q
        for q in json.loads(
            (ROOT / "evaluator/web_holdout/questions.json").read_bytes()
        )
        if q["id"] == "chip-tariff"
    )
    task = Task(question["question"], question["cutoff"])
    job = core.Search(
        query=task.question.split("?")[0][:240], titles=[], filing_terms=""
    )
    rows, selected, receipts = gateway_selection(directory, task, job, live)
    return {
        "question": task.question,
        "cutoff": task.cutoff,
        "search": job.model_dump(),
        "pool_passages": len(rows),
        "selected_passages": len(selected),
        "rate_pair": matches(
            [p for p in selected if p.locator == sheets.LOCATOR],
            [notices.BASELINE.pattern],
        )[0],
        "search_receipts": receipts,
        "model_calls": 0,
    }


if __name__ == "__main__":
    from ..__main__ import offline

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cache", type=Path)
    actions = cli.add_mutually_exclusive_group()
    actions.add_argument(
        "--fetch",
        action="store_true",
        help="Populate missing archived public responses.",
    )
    actions.add_argument(
        "--live-gateway",
        action="store_true",
        help="Run the question-only public gateway in an empty directory.",
    )
    actions.add_argument(
        "--replay-gateway",
        action="store_true",
        help="Verify the saved question-only gateway trial offline.",
    )
    args = cli.parse_args()
    if not (args.fetch or args.live_gateway):
        offline()
    result = (
        gateway_trial(args.cache, args.live_gateway)
        if args.live_gateway or args.replay_gateway
        else run(args.cache, args.fetch)
    )
    print(json_bytes(result).decode(), end="")
