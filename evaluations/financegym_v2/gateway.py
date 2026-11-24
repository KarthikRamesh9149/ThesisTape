"""Search the dated archive and admit first-party release PDFs discovered by their dated URL."""

import json
import re
from datetime import datetime
from http.client import HTTPException
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit

from pypdf.errors import PyPdfError

from scripts.disney_hulu_case import CaseError
from scripts.focused_archive import FocusedArchive
from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes
from scripts.temporal_web import PublicHttp, candidates

from .evidence import (
    archived_passages,
    day,
    digest,
    local_passages,
    pdf_passages,
    publisher_bytes,
)

NETWORK_ERRORS = (URLError, ConnectionError, TimeoutError, HTTPException)

# Only publisher-specific, date-bearing paths. Discovery snippets and search engine dates are never evidence.
PUBLISHERS = (
    (
        "www150.statcan.gc.ca",
        "Statistics Canada",
        "America/Toronto",
        r"/n1/daily-quotidien/(\d{6})/dq\1[a-z]-eng\.(?:htm|pdf)",
        "%y%m%d",
    ),
    (
        "www.federalreserve.gov",
        "Federal Reserve",
        "America/New_York",
        r"/(?:newsevents/pressreleases/monetary|monetarypolicy/files/monetary)(\d{8})a(?:\.htm|1\.pdf)",
        "%Y%m%d",
    ),
    (
        "www.nintendo.co.jp",
        "Nintendo",
        "Asia/Tokyo",
        r"/ir/pdf/\d{4}/(\d{6})(?:_\d+)?e\.pdf",
        "%y%m%d",
    ),
    (
        "www.berkshirehathaway.com",
        "Berkshire Hathaway",
        "America/Chicago",
        r"/news/([a-z]{3}\d{4})\.pdf",
        "%b%d%y",
    ),
)


def direct_edition(url, cutoff):
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or parts.query
        or parts.fragment
        or parts.netloc != parts.hostname
    ):
        return None
    for host, publisher, zone, pattern, fmt in PUBLISHERS:
        if parts.hostname != host:
            continue
        m = re.fullmatch(pattern, parts.path)
        if not m:
            continue
        try:
            published = datetime.strptime(m[1], fmt).date()
        except ValueError:
            return None
        if published > day(cutoff):
            return None
        if host == "www.nintendo.co.jp" and parts.path.split("/")[3] != str(
            published.year
        ):
            return None
        if host == "www150.statcan.gc.ca":
            url = url.removesuffix(".htm") + ".pdf" if url.endswith(".htm") else url
        if host == "www.federalreserve.gov":
            url = f"https://{host}/monetarypolicy/files/monetary{m[1]}a1.pdf"
        return {
            "id": m[1],
            "date": published.isoformat(),
            "available": published.isoformat(),
            "title": f"{publisher} release of {published}",
            "publisher": publisher,
            "zone": zone,
            "url": url,
        }
    return None


class PublicGateway:
    def __init__(self, task, directory, edition_cache, *, http=None):
        self.task, self.directory, self.cache = task, Path(directory), edition_cache
        self.http = http or PublicHttp()
        self.publisher_http = http or publisher_bytes
        self.archive = FocusedArchive(
            task.cutoff, self.directory, question=task.question, http=self.http
        )
        self.library = None
        self.health = []

    def _archive_search(self, job, cutoff):
        options = {
            "max_date": cutoff,
            "titles": job.titles,
            "filing_terms": job.filing_terms,
            "limit": 9,
        }
        try:
            return self.archive.search(job.query, **options)
        except NETWORK_ERRORS as error:
            failure = getattr(error, "code", type(error).__name__)
        # A dated discovery receipt can remain usable when reopening its full text fails.
        # The caller checks every passage against the cutoff again before exposing it.
        try:
            result = self.archive.underlying.search(job.query, **options)
        except NETWORK_ERRORS as error:
            result = {
                "request": {"max_date": cutoff},
                "sources": [],
                "service_failures": {
                    "archive_search": getattr(error, "code", type(error).__name__)
                },
            }
        return {
            **result,
            "service_failures": {
                **result["service_failures"],
                "archive_reopen": failure,
            },
        }

    def __call__(self, jobs, cutoff):
        if self.task.cutoff != cutoff:
            raise ValueError("Gateway cutoff changed")
        if self.library is None:
            self.library = local_passages(cutoff, self.cache)
        passages = list(self.library)
        for job in jobs:
            found = self._archive_search(job, cutoff)
            passages.extend(archived_passages(found, cutoff))
            failures = {}
            cache_id = digest(json_bytes([cutoff, job.query]))
            previous = self.directory / f"publishers-{cache_id}.json"
            manifest = self.directory / f"publishers-v2-{cache_id}.json"
            entries = []
            if not manifest.exists() and previous.exists():
                old = json.loads(previous.read_bytes())
                # Old default transport rejected publisher hosts before opening a connection.
                # Reuse successful evidence and keep the original receipt intact.
                if any(
                    old["failures"].get(host) == "CaseError" for host, *_ in PUBLISHERS
                ):
                    entries = list(old["entries"])
                else:
                    manifest = previous
            if not manifest.exists():
                try:
                    urls = candidates(self.http, job.query, cutoff)
                except (OSError, HTTPException, ValueError, CaseError) as error:
                    urls = []
                    failures["publisher_discovery"] = getattr(
                        error, "code", type(error).__name__
                    )
                requested = {r["url"] for r in entries}
                for url in urls:
                    if len(requested) >= 4:
                        break
                    row = direct_edition(url, cutoff)
                    if not row or row["url"] in requested:
                        continue
                    requested.add(row["url"])
                    try:
                        raw = self.publisher_http(row["url"], max_bytes=18_000_000)
                        row["sha256"] = digest(raw)
                        pdf_passages(row, raw)
                        publish(self.directory / (row["sha256"] + ".pdf"), raw)
                        entries.append(row)
                    except (
                        OSError,
                        HTTPException,
                        ValueError,
                        CaseError,
                        RuntimeError,
                        PyPdfError,
                    ) as error:
                        failures[urlsplit(row["url"]).hostname] = getattr(
                            error, "code", type(error).__name__
                        )
                publish(
                    manifest, json_bytes({"entries": entries, "failures": failures})
                )
            record = json.loads(manifest.read_bytes())
            for row in record["entries"]:
                if not direct_edition(row["url"], cutoff) or day(
                    row["available"]
                ) > day(cutoff):
                    raise ValueError("Unapproved publisher edition in cache")
                if not re.fullmatch(r"[0-9a-f]{64}", row["sha256"]):
                    raise ValueError("Invalid publisher object hash")
                expected = direct_edition(row["url"], cutoff)
                if {k: v for k, v in row.items() if k != "sha256"} != expected:
                    raise ValueError("Changed publisher provenance")
                passages.extend(
                    pdf_passages(
                        row, (self.directory / (row["sha256"] + ".pdf")).read_bytes()
                    )
                )
            self.health.append(
                {
                    "query": job.query,
                    "archive_sources": len(found["sources"]),
                    "direct_editions": len(record["entries"]),
                    "failures": {**record["failures"], **found["service_failures"]},
                }
            )
        return passages
