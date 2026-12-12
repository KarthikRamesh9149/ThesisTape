"""Inject one unavailable URL per case. Only the CDX request and alternate bytes are live."""

import argparse
import json
from pathlib import Path
from urllib.error import HTTPError

from scripts.temporal_web import PublicHttp

from .. import cma_documents as cma
from ..evidence import digest
from ..quality_account import require
from .repair21 import reach


def measure(root, name):
    # Use the latest same-original release actually found in the preceding cold run.
    rows, _, sha = reach.saved(root / "cold", name)
    question, cutoff, _ = reach.PROBES[name]
    edition = max(p.edition for p in rows if cma.release_paragraph(p, cutoff))
    stamp, original = cma.NEWS.fullmatch(edition).groups()
    blocked = f"https://web.archive.org/web/{stamp}id_/{original}"
    service = PublicHttp()
    log = []
    folder = root / "mechanism" / name
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)

    def fetch(url, *, max_bytes):
        if url == blocked:
            raise HTTPError(
                url,
                302,
                "simulated redirect",
                {"Location": "https://example.org/never"},
                None,
            )
        if not log:
            require(
                url.startswith("https://web.archive.org/cdx/search/cdx?")
                and max_bytes <= 30000,
                "Directory only",
            )
        else:
            capture = cma.NEWS.fullmatch(url.replace("id_/", "/", 1))
            require(
                len(log) < 3
                and capture
                and capture[1] != stamp
                and capture[1][:8] <= cutoff.replace("-", "")
                and capture[2] == original,
                "Unexpected request",
            )
        record = {"request": url}
        log.append(record)
        try:
            raw = service(url, max_bytes=max_bytes)
        except cma.ERRORS as error:
            record["failure"] = getattr(error, "code", type(error).__name__)
            raise
        record["sha256"] = digest(raw)
        with (folder / f"{len(log)}.bin").open("xb") as out:
            out.write(raw)
        return raw

    reader = cma.capture_reader(fetch)
    try:
        reader(blocked)
    except HTTPError as exc:
        require(exc.code == 302, "Wrong injected failure")
    lead, errors = cma._recover_release(reader, question, cutoff)
    result = {
        "cold_sha256": sha,
        "simulated_unavailable": edition,
        "live_archive_reads": log,
        "alternate": lead.edition if lead else None,
        "errors": errors,
    }
    with (folder / "result.json").open("x") as f:
        json.dump(result, f, indent=2, sort_keys=True)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--public-read", required=True, choices=("markets", "sports"))
    args = parser.parse_args()
    print(json.dumps(measure(args.root, args.public_read), indent=2))
