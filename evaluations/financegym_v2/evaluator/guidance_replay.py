"""Replay the registered revenue forecasts and statement checks from saved SEC responses."""

import argparse
import io
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes

from ..evidence import digest
from .guidance_actuals import audit
from .guidance_sources import discover, extract, transport
from .guidance_study import DATA, evaluate, forecast

ARCHIVE = DATA / "sec-responses.zip"
LOCK = DATA / "sec-responses.sha256"
RESULTS = DATA.parents[1] / "research" / "revenue-guidance-results.json"


def check(get):
    index = discover(get)
    if index["failures"]:
        raise ValueError("Missing original filings in the registered comparison")
    rows = extract(get, index)
    predictions = forecast(rows)
    score = evaluate(predictions, rows)
    statements = audit(rows, get)
    if statements["matched"] != statements["checked"]:
        raise ValueError(
            "A release headline disagrees with its original financial statement"
        )
    for data, path in (
        (rows, DATA / "releases.json"),
        (predictions, DATA / "forecasts.json"),
        (score, RESULTS),
        (statements, DATA / "statement-check.json"),
    ):
        if json_bytes(data) != path.read_bytes():
            raise ValueError(f"Saved {path.name} differs from the original sources")
    exact = {
        (r["issuer"], r["period"]): r["statement_usd_bn"] for r in statements["cases"]
    }
    sensitivity = evaluate(
        predictions,
        [r | {"actual_usd_bn": exact[r["issuer"], r["period"]]} for r in rows],
    )
    return {
        "original_8k_exhibits": len(index["originals"]),
        "release_headlines_checked": statements["checked"],
        "statement_matches": statements["matched"],
        "enrolled": len(predictions),
        "passed_registered_rule": score["passes_registered_rule"],
        "scored_with_statement_precision": {
            "passed_registered_rule": sensitivity["passes_registered_rule"],
            "pooled": sensitivity["pooled"],
        },
        "model_calls": 0,
    }


def pack(directory):
    cached = transport(directory / "raw", False)
    sources, objects = {}, {}

    def collect(url, *, max_bytes):
        body = cached(url, max_bytes=max_bytes)
        sha = digest(body)
        if sha != sources.setdefault(url, sha):
            raise ValueError("One SEC URL returned conflicting bytes")
        objects[sha] = body
        return body

    check(collect)
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as z:
        for name, raw in sorted(
            ({"sources.json": json_bytes(sources)} | objects).items()
        ):
            info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            z.writestr(info, raw)
    return buffer.getvalue()


def replay(archive):
    raw = archive.read_bytes()
    if digest(raw) != LOCK.read_text().strip():
        raise ValueError("The frozen SEC archive changed")
    with ZipFile(io.BytesIO(raw)) as z:
        sources = json.loads(z.read("sources.json"))
        if sorted(z.namelist()) != sorted({"sources.json", *sources.values()}):
            raise ValueError("Unexpected members in the SEC archive")
        used = set()

        def get(url, *, max_bytes):
            sha = sources[url]
            if not 0 < z.getinfo(sha).file_size <= max_bytes:
                raise ValueError("Unexpected size for saved SEC response")
            body = z.read(sha)
            if digest(body) != sha:
                raise ValueError("Original SEC response differs from its receipt")
            used.add(url)
            return body

        result = check(get)
        if used != set(sources):
            raise ValueError("Unused source in the registered archive")
        return result | {
            "public_responses": len(sources),
            "archive_sha256": digest(raw),
        }


if __name__ == "__main__":
    from ..__main__ import offline

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("pack", "verify"))
    cli.add_argument("--cache", type=Path)
    cli.add_argument("--archive", type=Path, default=ARCHIVE)
    args = cli.parse_args()
    offline()
    if args.action == "pack":
        if args.cache is None:
            cli.error("pack requires a local --cache directory")
        raw = pack(args.cache)
        publish(args.archive, raw)
        print(digest(raw))
    else:
        print(json_bytes(replay(args.archive)).decode(), end="")
