"""Recheck the published Form 4 study against hash-pinned SEC originals without running a model."""

import argparse
import gzip
import json
import re
from pathlib import Path

from scripts.disney_hulu_case import read_saved_file
from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes

from ..__main__ import offline
from ..evidence import digest, publisher_bytes
from . import ownership_study as study

REGISTERS = (study.CASES, study.CASES.with_name("ownership-transfer.json"))
PACKET = study.CASES.with_name("ownership_witness") / "packets.json.gz"


def freeze(folder):
    cases, files = {}, {}
    for registry in REGISTERS:
        for case in json.loads(registry.read_bytes()):
            ticker, q = case["ticker"], study.quarter(case)
            raw = (folder / "after" / ticker / "retrieval.json").read_bytes()
            receipt = json.loads(raw)
            if (receipt["question"], receipt["cutoff"]) != (
                case["question"],
                case["cutoff"],
            ):
                raise ValueError("Unexpected study assignment")
            selected = [p for p in receipt["selected"] if p["kind"] == "sec_ownership"]
            used = {re.sub(r"/xslF345X\d{2}/", "/", p["url"]) for p in selected}
            sources = [
                s
                for h in receipt["health"]
                if h.get("source") == "SEC Form 4"
                for s in h["originals"]
                if s["raw_url"] in used
            ]
            if {s["raw_url"] for s in sources} != used:
                raise ValueError("Missing receipt for a selected filing")
            cases[ticker] = {
                "retrieval_sha256": digest(raw),
                "sources": sources,
                "selected": selected,
            }
            if q not in files:
                files[q] = digest((folder / (q + ".zip")).read_bytes())
    return {
        "registers": {p.name: digest(p.read_bytes()) for p in REGISTERS},
        "quarters": files,
        "cases": cases,
    }


def ensure_file(path, url, sha, accept, *, fetch):
    if not re.fullmatch("[a-f0-9]{64}", sha):
        raise ValueError("Invalid source hash")
    if not path.exists() and fetch:
        raw = publisher_bytes(url, accept=accept)
        if digest(raw) != sha:
            raise ValueError("SEC published different source bytes at " + url)
        publish(path, raw)
    if digest(read_saved_file(path)) != sha:
        raise ValueError("Changed local SEC source " + path.name)


def replay(folder, packet, *, fetch=False):
    if packet["registers"] != {p.name: digest(p.read_bytes()) for p in REGISTERS}:
        raise ValueError("Study questions changed")
    cases = [c for p in REGISTERS for c in json.loads(p.read_bytes())]
    if set(packet["cases"]) != {c["ticker"] for c in cases} or set(
        packet["quarters"]
    ) != {study.quarter(c) for c in cases}:
        raise ValueError("Study assignments or quarters changed")
    for q, sha in packet["quarters"].items():
        ensure_file(
            folder / (q + ".zip"),
            study.QUARTERS + q + "_form345.zip",
            sha,
            "application/zip,application/octet-stream",
            fetch=fetch,
        )
    results = {}
    for case in cases:
        item = packet["cases"][case["ticker"]]
        for source in item["sources"]:
            url, sha = source["raw_url"], source["sha256"]
            match = re.fullmatch(
                r"https://www\.sec\.gov/Archives/edgar/data/[1-9]\d*/(\d{18})/[\w.-]+\.xml",
                url,
                re.ASCII,
            )
            if (
                not match
                or match[1] != source["accession"].replace("-", "")
                or not source["filed"] <= source["available"] <= case["cutoff"]
            ):
                raise ValueError("Invalid original SEC source registration")
            ensure_file(
                folder / ("sec-ownership-" + sha + ".xml"),
                url,
                sha,
                "application/xml,text/xml",
                fetch=fetch,
            )
        if not fetch:
            ref = study.reference(case, folder / (study.quarter(case) + ".zip"))
            originals = study.originals([{"originals": item["sources"]}], folder)
            result = study.grade(case, ref, item["selected"], originals)
            if result["unmatched_rows"] or result["checked_rows"] != len(
                item["selected"]
            ):
                raise ValueError(
                    "A writer-visible row did not match its dated originals: "
                    + case["ticker"]
                )
            results[case["ticker"]] = result
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "fetch", "verify"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--packet", type=Path, default=PACKET)
    args = parser.parse_args()
    if args.action != "fetch":
        offline()
    if args.action == "freeze":
        publish(args.packet, gzip.compress(json_bytes(freeze(args.directory)), mtime=0))
    else:
        args.directory.mkdir(exist_ok=True, parents=True)
        result = replay(
            args.directory,
            json.loads(gzip.decompress(args.packet.read_bytes())),
            fetch=args.action == "fetch",
        )
        if args.action == "verify":
            print(json_bytes(result).decode(), end="")
