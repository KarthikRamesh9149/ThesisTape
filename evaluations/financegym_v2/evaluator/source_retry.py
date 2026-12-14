"""Reopen only empty historical pools via SEC routes. No models and no answer keys."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from evaluations.financegym import runner
from scripts.disney_hulu_case import read_saved_file
from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes

from .. import evidence, ownership, tenders, web_session, workflow
from ..__main__ import offline
from .rehearsal import exercise


def measure(questions, record, cache, *, fetch=False):
    if not fetch:
        offline()
    cache.mkdir(exist_ok=True, parents=True)

    def http(url, *, max_bytes):
        if not url.startswith(("https://data.sec.gov/", "https://www.sec.gov/")):
            raise ValueError("Unexpected publisher")
        path = cache / evidence.digest(url.encode())
        if not path.exists() and fetch:
            accept = (
                "application/json"
                if url.endswith(".json")
                else "text/html"
                if url.endswith(".htm")
                else "application/xml,text/xml"
            )
            publish(
                path, evidence.publisher_bytes(url, accept=accept, max_bytes=max_bytes)
            )
        data = read_saved_file(path)
        if len(data) > max_bytes:
            raise ValueError("Oversized document")
        return data

    directory = json.loads(http(ownership.REGISTRY, max_bytes=3_000_000))
    results = []
    for row, r in zip(
        runner.tasks(questions),
        map(json.loads, record.read_bytes().splitlines()),
        strict=True,
    ):
        if row["task_id"] != r["id"]:
            raise ValueError("Different task order")
        if r["pool"]:
            continue
        t = workflow.Task(row["question"], row["cutoff"])
        ids = ownership.issuers(directory, [], t.question)
        items, receipts = [], []
        with TemporaryDirectory() as name:
            folder = Path(name)
            for cik, hints in ids:
                if ownership.TOPIC.search(t.question):
                    ps, health = ownership.search(
                        cik, hints, t.question, t.cutoff, http, http, folder
                    )
                elif tenders.TOPIC.search(t.question):
                    ps, health = tenders.search(
                        cik, t.question, t.cutoff, http, http, folder
                    )
                else:
                    continue
                items.extend(ps)
                receipts.append(health)
            restored = web_session.restore_passages(
                {"passages": [p.public() for p in items], "search_health": receipts},
                t.cutoff,
                folder,
                t.question,
            )
            if items != restored:
                raise ValueError("Source replay mismatch")
            trace = exercise(t, [], items)
            visible = evidence.select(items, [t.question], t.cutoff)
            results.append(
                {
                    "id": row["task_id"],
                    "order": r["order"],
                    "cutoff": t.cutoff,
                    "receipts": receipts,
                    "offer_terms_in_initial_selection": {
                        k: any(k in p.text.casefold() for p in visible.values())
                        for k in (
                            "antitrust",
                            "poison pill",
                            "negotiating",
                            "financing",
                            "commitment letter",
                            "several, but not joint",
                            "subject solely",
                        )
                    }
                    if tenders.TOPIC.search(t.question)
                    else None,
                    "trace": trace,
                }
            )
    return {
        "scope": "Question-only SEC source retest with no planner hints. Writer handoff uses an empty fixture. No issuer or answer preselected.",
        "registry_sha256": evidence.digest(
            http(ownership.REGISTRY, max_bytes=3_000_000)
        ),
        "cases": results,
        "model_calls": 0,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("questions", "record", "cache"):
        parser.add_argument(field, type=Path)
    parser.add_argument("--fetch-public-sec", action="store_true")
    args = parser.parse_args()
    print(
        json_bytes(
            measure(
                args.questions, args.record, args.cache, fetch=args.fetch_public_sec
            )
        ).decode(),
        end="",
    )
