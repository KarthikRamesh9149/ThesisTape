"""Reopen public primary sources by organisation and reference period with no model or answer routing."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.disney_hulu_case import read_saved_file
from scripts.sol_baseline import json_bytes

from .. import (
    evidence,
    gateway,
    issuer_events,
    ownership,
    preparation_spend,
    statcan_cpi,
    web_session,
    workflow,
)
from ..__main__ import offline


def measure(cache):
    offline()
    root = preparation_spend.BASE

    def example(file, index):
        return json.loads((root / (file + ".json")).read_bytes())["cases"][index]

    def http(url, *, max_bytes):
        if url.startswith(statcan_cpi.HOST + "/"):
            path = cache / "cpi" / url.split("/")[-1]
        else:
            path = cache / "current-exhibits" / evidence.digest(url.encode())
            if read_saved_file(path.with_suffix(".url")).decode() != url:
                raise ValueError("Wrong source identity")
        raw = read_saved_file(path)
        if len(raw) > max_bytes:
            raise ValueError("Oversized file")
        return raw

    directory = json.loads(http(ownership.REGISTRY, max_bytes=3_000_000))
    checks = {}
    for title, c in [
        ("Target Corporation", example("extension", 0)),
        ("Capital One Financial Corporation", example("extension", 1)),
        ("NVIDIA", example("discovery", 1)),
        (
            "Amazon.com Inc",
            {
                "question": "What did Amazon's earnings say about AWS growth and operating profit?",
                "cutoff": "2024-05-06",
            },
        ),
    ]:
        q, dt = c["question"], c["cutoff"]
        cik, names = ownership.issuers(directory, [title], q)[0]
        if title not in names or not issuer_events.relevant(q):
            raise ValueError("Issuer lead failed")
        with TemporaryDirectory() as d:
            items, receipt = issuer_events.search(cik, q, dt, http, http, Path(d))
            restored = web_session.restore_passages(
                {"passages": [p.public() for p in items], "search_health": [receipt]},
                dt,
                Path(d),
                q,
            )
            if not items or items != restored:
                raise ValueError("No verified release")
            chosen = evidence.select(items, [q], dt)
            text = " ".join(
                p.text
                for p in [
                    *chosen.values(),
                    *evidence.find_primary(chosen, items, q, dt).values(),
                ]
            )
            # Test only after the reader has returned. These terms never enter a query.
            terms = {
                "Target Corporation": [
                    "Number of transactions (1.7)",
                    "Average transaction amount (2.8)",
                    "5.8 percent",
                    "3 to 5 percent",
                ],
                "Capital One Financial Corporation": [
                    "1.0192",
                    "network synergies of $1.2 billion",
                    "expense synergies of $1.5 billion",
                    "late 2024 or early 2025",
                ],
                "NVIDIA": ["122%", "154%", "$32.5 billion"],
                "Amazon.com Inc": [
                    "17%",
                    "$25.0 billion",
                    "$9.4 billion",
                    "$5.1 billion",
                ],
            }[title]
            checks[title] = {
                "cutoff": dt,
                "originals": receipt["originals"],
                "url": items[0].edition,
                "index_sha256": receipt["index_sha256"],
                "verified_passages": len(restored),
                "selected": {term: term in text for term in terms},
            }
    cpi = {}
    for month, dt in (
        ("February", "2024-03-26"),
        ("April", "2024-05-24"),
        ("August", "2024-09-23"),
    ):
        q = f"Statistics Canada {month} 2024 inflation, shelter and energy"
        with TemporaryDirectory() as d:
            gw = gateway.PublicGateway(
                workflow.Task(q, dt), Path(d), Path(d), http=http
            )
            ps, failures = gw._cpi(dt)
            cover = statcan_cpi.cover_period(ps)
            chosen = statcan_cpi.selected(ps, {}, q, evidence.day(dt), 3600)
            record = {
                "period": cover,
                "cutoff": dt,
                "failure_count": len(failures),
                "page_numbers": [p.locator for p in chosen],
            }
            if ps:
                record["edition"] = ps[0].edition
                record["sha256"] = evidence.digest(
                    http(ps[0].edition, max_bytes=3_000_000)
                )
                replay, _ = gateway.PublicGateway(
                    workflow.Task(q, dt), Path(d), Path(d), http=http
                )._cpi(dt)
                if replay != ps:
                    raise ValueError("CPI replay differs")
            if month == "April":
                text = " ".join(p.text for p in chosen)
                record["selected"] = {
                    t: t in text
                    for t in ("2.7%", "2.9%", "6.4", "6.1%", "Energy3", "4.5")
                }
            if month == "August":
                _, urls = statcan_cpi.release_groups(q, evidence.day(dt))[0]
                record.update(rejected_url=urls[0], error=failures.get(urls[0]))
                raw = http(urls[0], max_bytes=3_000_000)
                record["sha256"] = evidence.digest(raw)
                try:
                    evidence.pdf_passages(
                        {
                            **gateway.direct_edition(urls[0], dt),
                            "sha256": record["sha256"],
                        },
                        raw,
                    )
                except ValueError as exc:
                    record["reason"] = str(exc)
                else:
                    raise ValueError("Revision was admitted")
            cpi[month] = record
    return {
        "scope": "Focused development tests with supplied issuer names and a closed cache of real documents. Checks extraction and context selection, not open discovery, forecasting or independent grades.",
        "registry_sha256": evidence.digest(
            http(ownership.REGISTRY, max_bytes=3_000_000)
        ),
        "sec": checks,
        "cpi": cpi,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    print(json_bytes(measure(parser.parse_args().cache)).decode(), end="")
