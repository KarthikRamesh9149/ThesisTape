"""Rehearse archived, encyclopedia-only writer inputs with the same frozen SEC responses."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError

from scripts.disney_hulu_case import read_saved_file
from scripts.sol_baseline import json_bytes

from .. import ownership, pilot
from ..__main__ import offline
from ..evidence import digest
from ..gateway import PublicGateway
from ..quality_account import pinned, require
from ..web_session import WebSession
from ..workflow import Task
from .rehearsal import archive, exercise

REPLAY = "2e24095f2772ea572bcefeb59178679772fdde56c1d756716a34828f252ac45b"
RESPONSES = "7f2f0a8e915a77ab7d954edcc7ff9cbbf9428b05e3bc4ee87beaf2a5dec6f636"
TARGETS = "b99a5aebad66f3f4eb6671a2caaf8509c6792b7d709fff34b7e8a1104b1abeac"


def recover(task, cache, hashes):
    indices = set()

    def read(url, *, max_bytes):
        if not url.startswith(("https://www.sec.gov/", "https://data.sec.gov/")):
            raise URLError("SEC transport only")
        key = digest(url.encode())
        require(key in hashes, "Missing response, stop the paired replay")
        raw = read_saved_file(cache / key)
        require(
            len(raw) <= max_bytes and digest(raw) == hashes[key], "Invalid response"
        )
        if m := re.fullmatch(
            re.escape(ownership.SUBMISSIONS) + r"CIK(\d{10})\.json", url
        ):
            indices.add(m[1].lstrip("0"))
        return raw

    with TemporaryDirectory() as directory:
        folder = Path(directory)
        session = WebSession(task, folder)
        session.gateway = PublicGateway(task, folder, folder, http=read)
        session.gateway.library = []
        record = {"ticket": task.public(), "corpus_sha256": session.policy}
        lookup = session.bind(record, lambda: None)
        candidates = []

        def search(jobs, cutoff):
            require(not any(j.titles for j in jobs), "Unexpected issuer hint")
            rows = lookup(jobs, cutoff)
            candidates.extend(rows)
            return rows

        visible = []
        result = exercise(task, [], [], lookup=search, inspect_writer=visible.extend)
        replay = WebSession(task, folder)
        repeated = exercise(task, [], [], lookup=replay.bind(record))
        require(
            repeated == result and replay.gateway is None,
            "Search receipt replay failed",
        )
        require(all(p.available <= task.cutoff for p in candidates), "Future source")
        return (
            indices,
            list(dict.fromkeys(candidates)),
            visible,
            result["packet_sha256"],
        )


def measure(target, indices, candidates, isolated, mixed):
    cik, action, name = target

    def matching(rows):
        return [p for p in rows if cik and f"/data/{cik}/" in p["edition"]]

    def hit(rows):
        for p in matching(rows):
            if action == "event":
                if p["kind"] != "sec_ownership" and re.search(
                    name, p["text"], re.IGNORECASE
                ):
                    return True
            elif p["kind"] == ownership.KIND and re.search(
                r"\. Code (" + action + r") \(", p["text"]
            ):
                owner = p["text"].partition(". 20")[0]
                if not name or re.search(
                    r"\b(?:" + name + r")\b", owner, re.IGNORECASE
                ):
                    return True
        return False

    return {
        "intended_index": cik in indices,
        "intended_source": bool(matching(candidates)),
        "issuer_reached_writer": bool(matching(isolated)),
        "only_other_issuers": bool(isolated) and not matching(isolated),
        "target_found": hit(candidates),
        "target_in_isolation": hit(isolated),
        "target_with_archive": hit(mixed),
        "issuer_with_archive": bool(matching(mixed)),
    }


def run(replay, cache, criteria):
    offline()
    raw = read_saved_file(replay)
    require(digest(raw) == REPLAY, "Different source cohort")
    weak = {
        r["id"]: r
        for r in map(json.loads, raw.splitlines())
        if r["source_kinds"] == ["wikimedia_revision"]
    }
    require(len(weak) == 41, "Missing historical cases")
    hashes = {f.name: digest(read_saved_file(f)) for f in cache.iterdir()}
    require(digest(json_bytes(hashes)) == RESPONSES, "Changed SEC transport")
    attempts = {}
    for ident, question, cutoff, queries, pool in archive():
        if ident not in weak:
            continue
        record = weak[ident]
        task = Task(question, cutoff)
        original = exercise(task, queries, pool)
        require(
            original["packet_sha256"] == record["packet_sha256"],
            "Changed original selection",
        )
        ids, added, isolated, first = recover(task, cache, hashes)
        mixed = []
        merged = exercise(task, queries, [*pool, *added], inspect_writer=mixed.extend)
        attempts[str(record["order"])] = (
            ids,
            [p.public() for p in added],
            isolated,
            mixed,
            first,
            merged["packet_sha256"],
        )
    require(len(attempts) == 41, "Incomplete replay")
    # Open the register only when every request and both author selections are complete.
    targets = pinned(criteria, TARGETS)
    require(set(targets) <= attempts.keys(), "Unexpected case label")
    results = {}
    totals = Counter()
    for order, (ids, found, isolated, mixed, first, last) in attempts.items():
        scores = measure(targets.get(order, ("", "", "")), ids, found, isolated, mixed)
        totals.update(scores)
        results[order] = {**scores, "isolated": first, "mixed": last}
    return {
        "workflow": pilot.registration(),
        "n": len(attempts),
        "registered": len(targets),
        "totals": dict(totals),
        "rows": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for item in ("replay", "cache", "criteria"):
        parser.add_argument(item, type=Path)
    print(json.dumps(run(**vars(parser.parse_args())), indent=2, sort_keys=True))
