"""Measure what the frozen candidate can retrieve, without generating or grading a model answer."""

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from evaluations.financebench import corpus as financebench
from scripts.focused_archive import facets
from scripts.paired_packet import PacketCorpus
from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes

from ..__main__ import offline
from ..evidence import (
    CACHE,
    Passage,
    archived_passages,
    digest,
    editions,
    find_primary,
    open_pages,
    page_chunks,
    pdf_passages,
    publisher_bytes,
    select,
)
from ..gateway import PublicGateway, direct_edition
from ..history import RESULTS, SUBMISSION
from ..pilot import paired_gate, registration
from ..workflow import Task
from .checks import fixed_page_requests

COHORT = "5a13882ac64b393fd941e7c4920ada2e2a920369a82d312d6372cb5e2c8ef710"


def cohort():
    spec = json.loads((financebench.FOLDER / "registration.json").read_bytes())
    if (
        digest(json_bytes(spec)) != COHORT
        or len({r["company"] for r in spec["cases"]}) != 24
    ):
        raise ValueError("Historical issuer registration changed")
    return spec


def rank_filing(row):
    directory = financebench.PACKETS / row["case_id"]
    packet = PacketCorpus(directory, row["packet_sha256"])
    (source,) = packet.sources
    if source["sha256"] != row["pdf_sha256"] or source["url"] != row["source_url"]:
        raise ValueError("Different issuer edition")
    pdf = PdfReader(
        BytesIO((directory / "objects" / (source["sha256"] + ".pdf")).read_bytes())
    )
    cutoff = packet.case.cutoff[:10]
    pool = [
        Passage(
            source["title"],
            source["url"] + f"#page={number}",
            source["url"],
            row["company"],
            source["published"][:10],
            "publisher_pdf",
            f"p. {number}",
            block,
        )
        for number, page in enumerate(pdf.pages, 1)
        for block in page_chunks(page)
    ]
    question = packet.case.question
    queries = facets(question) or [question]
    initial = select(pool, queries, cutoff)
    expanded = [
        *initial.values(),
        *open_pages(
            initial, pool, fixed_page_requests(initial, queries), cutoff
        ).values(),
        *find_primary(initial, pool, question, cutoff).values(),
    ]

    def pages(passages):
        return sorted({int(p.locator.removeprefix("p. ")) for p in passages})

    return {
        "case_id": row["case_id"],
        "pdf_pages": len(pdf.pages),
        "first_pages": pages(initial.values()),
        "expanded_pages": pages(expanded),
    }


def select_filings():
    rows = cohort()["cases"]
    candidate = registration()
    with ProcessPoolExecutor(max_workers=4, initializer=blind_worker) as pool:
        selected = list(pool.map(rank_filing, rows))
    if registration() != candidate:
        raise ValueError("Candidate changed during ranking")
    return {"candidate": candidate, "cohort": COHORT, "selected": selected}


def blind_worker():
    offline()
    gold = (financebench.CACHE / "financebench_open_source.jsonl").resolve()

    def deny(event, args):
        if (
            event == "open"
            and isinstance(args[0], (str, bytes))
            and Path(os.fsdecode(args[0])).resolve() == gold
        ):
            raise PermissionError(
                "Issuer reference answers are closed during selection"
            )

    sys.addaudithook(deny)


def score_filings(packet):
    spec = cohort()
    if packet["cohort"] != COHORT or packet["candidate"] != registration():
        raise ValueError("Different candidate or company registration")
    cases = {r["case_id"]: r for r in spec["cases"]}
    if [r["case_id"] for r in packet["selected"]] != list(cases):
        raise ValueError("Frozen selection does not cover the registered companies")
    data = (financebench.CACHE / "financebench_open_source.jsonl").read_bytes()
    if digest(data) != spec["question_file_sha256"]:
        raise ValueError("FinanceBench reference file changed")
    labels = {r["financebench_id"]: r for r in map(json.loads, data.splitlines())}
    rows = []
    for record in packet["selected"]:
        cid = record["case_id"]
        references = labels[cid]["evidence"]
        if not references or any(
            r["doc_name"] != cases[cid]["doc_name"] for r in references
        ):
            raise ValueError("Reference refers outside this issuer document")
        gold = {int(r["evidence_page_num"]) + 1 for r in references}
        first, expanded = set(record["first_pages"]), set(record["expanded_pages"])
        if not first <= expanded or not gold | expanded <= set(
            range(1, record["pdf_pages"] + 1)
        ):
            raise ValueError("Invalid page numbering or non-nested selection")
        rows.append(
            {
                "case": cid,
                "type": cases[cid]["type"],
                "gold_pages": len(gold),
                "first_hits": len(first & gold),
                "expanded_hits": len(expanded & gold),
                "selected_pages": len(expanded),
                "total_pages": record["pdf_pages"],
            }
        )

    def summary(group):
        return {
            "cases": len(group),
            "annotated_pages": sum(r["gold_pages"] for r in group),
            "first_page_hits": sum(r["first_hits"] for r in group),
            "expanded_page_hits": sum(r["expanded_hits"] for r in group),
            "any_page": sum(r["expanded_hits"] > 0 for r in group),
            "all_pages": sum(r["expanded_hits"] == r["gold_pages"] for r in group),
            "no_page": sum(r["expanded_hits"] == 0 for r in group),
        }

    return {
        "total": summary(rows),
        "by_type": {
            t: summary([r for r in rows if r["type"] == t])
            for t in sorted({r["type"] for r in rows})
        },
        "median_selected_pages": median(r["selected_pages"] for r in rows),
        "median_document_pages": median(r["total_pages"] for r in rows),
        "rows": rows,
    }


def archive_mix():
    manifest = json.loads((RESULTS / "manifest.json").read_bytes())
    answers = (RESULTS / "answers.jsonl").read_bytes()
    if digest(answers) != SUBMISSION:
        raise ValueError("Original submission changed")
    original = {
        (r["question"], r["cutoff"]) for r in map(json.loads, answers.splitlines())
    }
    seen, counts = set(), Counter()
    selection_sizes = []
    for name, sha in sorted(manifest["shards"].items()):
        path = RESULTS / name
        if digest(path.read_bytes()) != sha:
            raise ValueError("Archive shard changed")
        with ZipFile(path) as archive:
            cases = defaultdict(list)
            for entry in archive.namelist():
                cid, stage, member = entry.split("/", 2)
                if stage == "primary":
                    cases[cid].append(member)
            for cid, names in cases.items():

                def read(member, cid=cid, archive=archive):
                    return json.loads(archive.read(f"{cid}/primary/{member}"))

                run = read("run.json")
                question, cutoff = run["question"], run["cutoff"]
                if (question, cutoff) not in original or (question, cutoff) in seen:
                    raise ValueError("Unmatched or duplicated original intake")
                seen.add((question, cutoff))
                old = read("result.json") if "result.json" in names else {}
                queries, pool = [], []
                for member in sorted(names):
                    if member.startswith("searches/"):
                        body = read(member)["body"]
                        queries.append(body["request"]["query"])
                        pool.extend(archived_passages(body, cutoff))
                ordered = [s["query"] for s in old.get("searches", [])]
                terms = list(
                    dict.fromkeys(facets(question) + ordered + sorted(queries))
                )
                chosen = select(pool, terms or [question], cutoff)
                selection_sizes.append(len({p.edition for p in chosen.values()}))
                for part, passages in (("pool", pool), ("selected", chosen.values())):
                    kinds = {p.kind for p in passages}
                    counts[part + "_empty"] += not kinds
                    counts[part + "_only_wikipedia"] += kinds == {"wikimedia_revision"}
                    counts[part + "_has_wayback"] += "wayback" in kinds
                    counts[part + "_has_sec_filing"] += "sec_filing" in kinds
                    counts[part + "_only_wikipedia_or_wayback"] += bool(
                        kinds
                    ) and kinds <= {"wikimedia_revision", "wayback"}
    if seen != original or len(seen) != 400:
        raise ValueError("Incomplete question coverage")
    return {
        **counts,
        "cases": len(seen),
        "median_selected_editions": median(selection_sizes),
    }


def gate_example():
    ids = ["a", "b", "c", "d"]
    # One awarded point on one of five local forecast items in a single team report.
    rows = [
        {
            "case": cid,
            "arm": arm,
            "status": "complete",
            "pre": 0,
            "post": 1 / 40 if (cid, arm) == ("d", "team") else 0,
            "cost_usd": "0",
        }
        for cid in ids
        for arm in ("single", "team")
    ]
    return paired_gate(rows, expected_ids=ids)


def check_pdf(row):
    """Evaluator control for whether the publisher's current bytes satisfy the historical edition rules."""
    item = {"url": row["url"]}
    try:
        data = publisher_bytes(row["url"])
        item["sha256"] = digest(data)
        item["eligible_passages"] = len(
            pdf_passages({**row, "sha256": item["sha256"]}, data)
        )
    except (OSError, RuntimeError, ValueError, PyPdfError) as exc:
        item["error"] = str(exc)
    return item


def discovery_probe(cutoff, question, query, title, expected):
    from scripts.research_desk_agent import Search

    if set(expected) & {r["url"] for r in editions()}:
        raise ValueError("Discovery target already in the pilot library")
    job = Search(query=query, titles=[title], filing_terms="")
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        gateway = PublicGateway(Task(question, cutoff), folder, CACHE)
        gateway.library = []
        returned = gateway([job], cutoff)
        (manifest,) = folder.glob("publishers-v2-*.json")
        entries = json.loads(manifest.read_bytes())["entries"]
        return {
            **gateway.health[0],
            "cutoff": cutoff,
            "question": question,
            "expected_pdfs": expected,
            "found_expected_direct_pdf": any(r["url"] in expected for r in entries),
            "archive_publishers": sorted(
                {
                    p.publisher
                    for p in returned
                    if p.kind != "publisher_pdf" and p.publisher
                }
            ),
            "fetched_direct": [
                {"url": r["url"], "sha256": r["sha256"]} for r in entries
            ],
            # These direct checks run after discovery and cannot supply evidence to it.
            "expected_edition_checks": [
                check_pdf(direct_edition(url, cutoff)) for url in expected
            ],
        }


def live_publishers():
    """Use public HTTPS to measure known URL transport and question-led discovery separately."""
    catalog = {r["id"]: r for r in editions()}
    checks = []
    for sid in (
        "ca-retail",
        "fed-20240918",
        "berkshire-2024q2",
        "nintendo-h1-material",
    ):
        src = catalog[sid]
        row = direct_edition(src["url"], src["available"])
        if not row or row["url"] != src["url"]:
            raise ValueError("Invalid registered publisher probe")
        item = {
            **check_pdf(row),
            "publisher": src["publisher"],
            "cutoff": src["available"],
        }
        item["matches_registered_bytes"] = item.get("sha256") == src["sha256"]
        checks.append(item)
    # Fixed natural-language searches. Only the evaluator receives the expected URLs.
    probes = [
        (
            "2022-09-22",
            "What was the Federal Reserve's September 2022 decision on the federal funds target range?",
            "Federal Reserve September 21 2022 FOMC statement federal funds target range",
            "Federal Open Market Committee",
            [
                "https://www.federalreserve.gov/monetarypolicy/files/monetary20220921a1.pdf"
            ],
        ),
        (
            "2024-07-20",
            "How did Canadian retail sales volumes change in May 2024?",
            "Statistics Canada retail trade May 2024 retail volumes",
            "Retail sales",
            [
                "https://www150.statcan.gc.ca/n1/daily-quotidien/240719/dq240719a-eng.pdf"
            ],
        ),
        (
            "2024-02-25",
            "How did Berkshire Hathaway's operating earnings change in the fourth quarter and full year of 2023?",
            "Berkshire Hathaway fourth quarter full year 2023 operating earnings release",
            "Berkshire Hathaway",
            ["https://www.berkshirehathaway.com/news/feb2424.pdf"],
        ),
        (
            "2024-02-07",
            "How did Nintendo's operating profit change over the nine months to December 2023?",
            "Nintendo nine months December 2023 financial results operating profit February 2024",
            "Nintendo",
            [
                "https://www.nintendo.co.jp/ir/pdf/2024/240206_3e.pdf",
                "https://www.nintendo.co.jp/ir/pdf/2024/240206e.pdf",
            ],
        ),
    ]
    return {
        "checked_utc": datetime.now(UTC).date().isoformat(),
        "known_url_transport": checks,
        "unseeded_discovery": [discovery_probe(*probe) for probe in probes],
        "model_api_calls": 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=["select", "grade", "archives", "publishers"])
    parser.add_argument("output", type=Path)
    parser.add_argument("--selection", type=Path)
    args = parser.parse_args()
    if args.step != "publishers":
        offline()
    if args.step == "publishers":
        result = live_publishers()
    elif args.step == "select":
        result = select_filings()
    elif args.step == "archives":
        result = archive_mix()
    else:
        if args.selection is None:
            parser.error("grade requires the previously saved --selection")
        raw = args.selection.read_bytes()
        result = {
            "candidate_registration": registration(),
            "issuer_cohort_sha256": COHORT,
            "selection_sha256": digest(raw),
            "issuer_retrieval": score_filings(json.loads(raw)),
            "original_searches": archive_mix(),
            "illustrative_gate_example": gate_example(),
            "model_api_calls": 0,
        }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    publish(args.output, json_bytes(result))


if __name__ == "__main__":
    main()
