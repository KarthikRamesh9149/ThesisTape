"""Fetch first-party EDGAR exhibits and reproduce the dated revenue study receipts."""

import argparse
from pathlib import Path

from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes

from .. import guidance_filings, issuer_guidance
from ..evidence import digest, publisher_bytes
from .guidance_study import ISSUERS


def transport(directory, live):
    directory.mkdir(exist_ok=True, parents=True)

    def get(url, *, max_bytes):
        path = directory / (digest(url.encode()) + ".bin")
        if not path.exists():
            if not live:
                raise FileNotFoundError(url)
            raw = publisher_bytes(
                url,
                max_bytes=max_bytes,
                accept="application/json" if url.endswith(".json") else "text/html",
            )
            publish(path, raw)
        raw = path.read_bytes()
        if not 0 < len(raw) <= max_bytes:
            raise ValueError("Invalid saved SEC response size")
        return raw

    return get


def discover(directory, live):
    get = transport(directory / "raw", live)
    results, failures = [], []
    for issuer, cik in ISSUERS.items():
        # Includes the three earlier periods required for the very first forecast.
        for filing in guidance_filings.candidates(cik, "2020-12-01", "2026-03-31", get):
            try:
                source = guidance_filings.original(filing, "2026-03-31", get)
                if source:
                    raw = get(source["url"], max_bytes=12_000_000)
                    results.append({"issuer": issuer, **source, "sha256": digest(raw)})
                else:
                    failures.append(
                        {
                            "issuer": issuer,
                            "accession": filing["accession"],
                            "reason": "No unique original Exhibit 99.1",
                        }
                    )
            except (OSError, ValueError) as exc:
                failures.append(
                    {
                        "issuer": issuer,
                        "accession": filing["accession"],
                        "reason": str(exc),
                    }
                )
    return {"originals": results, "failures": failures}


def extract(directory, index):
    get = transport(directory / "raw", False)
    periods = {}
    for entry in sorted(
        index["originals"], key=lambda r: (r["accepted_utc"], r["accession"])
    ):
        issuer = entry["issuer"]
        if ISSUERS[issuer] != entry["cik"]:
            raise ValueError("Issuer and exhibit do not match")
        raw = get(entry["url"], max_bytes=12_000_000)
        if digest(raw) != entry["sha256"]:
            raise ValueError("Original earnings release bytes changed")
        rec = issuer_guidance.read(issuer, raw)
        if rec and "FY2021Q4" <= rec["period"] <= "FY2025Q4":
            periods.setdefault((issuer, rec["period"]), {**entry, **rec})
    return [r for _, r in sorted(periods.items())]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--live", action="store_true")
    cli.add_argument("--extract", action="store_true")
    args = cli.parse_args()
    if not args.live:
        from ..__main__ import offline

        offline()
    index = discover(args.directory, args.live)
    print(
        json_bytes(extract(args.directory, index) if args.extract else index).decode(),
        end="",
    )
