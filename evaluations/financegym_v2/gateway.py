"""Search the dated archive and admit first-party release PDFs discovered by their dated URL."""

import json
import re
from datetime import datetime
from http.client import HTTPException
from io import BytesIO
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from scripts.disney_hulu_case import CaseError
from scripts.focused_archive import FocusedArchive
from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes
from scripts.temporal_web import PublicHttp, candidates

from . import publisher_search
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


def bea_lead(url, cutoff):
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "www.bea.gov"
        or parsed.query
        or parsed.fragment
    ):
        return None
    match = re.fullmatch(
        r"/sites/default/files/(20\d\d-(?:0[1-9]|1[0-2]))/gdp[1-4]q\d{2}[-_](?:adv|2nd|3rd)\.pdf",
        parsed.path,
    )
    return match[1] if match and match[1] <= cutoff[:7] else None


def direct_edition(url, cutoff, raw=None):
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or parts.query
        or parts.fragment
        or parts.netloc != parts.hostname
    ):
        return None
    month = bea_lead(url, cutoff)
    if month and raw and raw.startswith(b"%PDF-"):
        # A GDP release URL dates only the month. The publisher's embargo dateline
        # supplies the exact public day. A future release mentioned later on p.1 is ineligible.
        pages = PdfReader(BytesIO(raw)).pages
        if not pages:
            return None
        header = " ".join((pages[0].extract_text() or "").split())[:800]
        witness = re.search(
            r"\bEMBARGOED UNTIL RELEASE AT\b.{0,70}?\b([A-Z][a-z]+ \d{1,2}, 20\d\d)\b",
            header,
            re.IGNORECASE,
        )
        if not witness or "gross domestic product" not in header.casefold():
            return None
        published = datetime.strptime(witness[1], "%B %d, %Y").date()
        if published.strftime("%Y-%m") != month or published > day(cutoff):
            return None
        return {
            "id": parts.path.rsplit("/", 1)[-1],
            "date": published.isoformat(),
            "available": published.isoformat(),
            "title": f"Bureau of Economic Analysis GDP release of {published}",
            "publisher": "Bureau of Economic Analysis",
            "zone": "America/New_York",
            "url": url,
        }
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
        self.publisher_attempts = {}
        self.blocked_publishers = {}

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

    def _publisher_record(self, job, found, cutoff):
        key = digest(json_bytes([cutoff, job.query]))
        manifest = self.directory / f"publishers-v3-{key}.json"
        if manifest.exists():
            return json.loads(manifest.read_bytes())
        entries, failures, counts = {}, {}, {}
        for prefix in ("publishers-v2-", "publishers-"):
            old = self.directory / (prefix + key + ".json")
            if old.exists():
                for row in json.loads(old.read_bytes())["entries"]:
                    self._saved_pdf(row, cutoff)
                    entries[row["url"]] = row
                break
        attempted = set()
        blocked = self.blocked_publishers
        substantive_hosts = set()
        end = day(cutoff)
        query = job.query
        context = query + " " + self.task.question

        def eligible(row, passages):
            host = urlsplit(row["url"]).hostname
            if (end - day(row["date"])).days <= 14 and publisher_search.substantive(
                host, context, passages
            ):
                substantive_hosts.add(host)

        for row in entries.values():
            eligible(row, self._saved_pdf(row, cutoff))

        def try_url(url, stage):
            row = direct_edition(url, cutoff)
            if not row and not bea_lead(url, cutoff):
                return False
            url = row["url"] if row else url
            if url in attempted or len(entries) >= 4:
                return False
            host = urlsplit(url).hostname
            if host in blocked or url in entries:
                return False
            attempted.add(url)
            counts[stage] = counts.get(stage, 0) + 1
            is_pdf = False
            try:
                cached = self.publisher_attempts.get(url)
                if cached is False:
                    return False
                if cached:
                    row = cached
                    passages = self._saved_pdf(row, cutoff)
                    is_pdf = True
                else:
                    raw = self.publisher_http(url, max_bytes=18_000_000)
                    is_pdf = raw.startswith(b"%PDF-")
                    if row is None:
                        row = direct_edition(url, cutoff, raw)
                        if row is None:
                            raise ValueError("No eligible publisher release dateline")
                    row["sha256"] = digest(raw)
                    passages = pdf_passages(row, raw)
                    if not passages:
                        raise ValueError("No usable dated PDF passages")
                    publish(self.directory / (row["sha256"] + ".pdf"), raw)
                    self.publisher_attempts[url] = row
                entries[url] = row
                eligible(row, passages)
            except (
                OSError,
                HTTPException,
                ValueError,
                RuntimeError,
                PyPdfError,
            ) as exc:
                reason = getattr(exc, "code", type(exc).__name__)
                if reason in (404, 410):
                    self.publisher_attempts[url] = False
                else:
                    failures[host] = reason
                if reason in (403, 429) or isinstance(
                    exc, (TimeoutError, ConnectionError)
                ):
                    blocked[host] = reason
            return is_pdf

        def search(query, tag):
            try:
                return candidates(self.http, query, cutoff)
            except (OSError, HTTPException, ValueError) as exc:
                failures[tag] = getattr(exc, "code", type(exc).__name__)
                return []

        for url in [
            *search(query, "publisher_discovery"),
            *(s.get("proof", {}).get("original_url", "") for s in found["sources"]),
        ]:
            if len(attempted) >= 4:
                break
            try_url(url, "public_search")
        for host, path in publisher_search.routes(context):
            if host in substantive_hosts or host in blocked or len(entries) >= 4:
                continue
            scoped = search(
                f"site:{host}{path} {query} filetype:pdf", "publisher_site_search"
            )
            for url in scoped[:6]:
                if urlsplit(url).hostname == host:
                    try_url(url, "publisher_site_search")
            if host in substantive_hosts or host in blocked or len(entries) >= 4:
                continue
            # Bounded, date-addressed earnings series first. No unverified response becomes evidence.
            for url in publisher_search.calendar_urls(host, context, end):
                exists = try_url(url, "release_calendar")
                if (
                    host == "www.nintendo.co.jp"
                    and exists
                    and host not in substantive_hosts
                ):
                    for suffix in ("_2e.pdf", "_3e.pdf", "_4e.pdf", "_5e.pdf"):
                        try_url(
                            url.removesuffix("e.pdf") + suffix, "release_supplement"
                        )
                        if host in substantive_hosts or host in blocked:
                            break
                if host in substantive_hosts or host in blocked or len(entries) >= 4:
                    break
            if host in substantive_hosts or host in blocked or len(entries) >= 4:
                continue
            try:
                leads = publisher_search.archived_links(self.http, host, path, end)
                for url in sorted(
                    (u for u in leads if bea_lead(u, cutoff)), reverse=True
                )[:4]:
                    try_url(url, "archive_index")
                rows = [r for u in leads if (r := direct_edition(u, cutoff))]
                for row in sorted(rows, key=lambda r: r["date"], reverse=True)[:4]:
                    try_url(row["url"], "archive_index")
            except (OSError, HTTPException, ValueError) as exc:
                failures["publisher_archive_index"] = getattr(
                    exc, "code", type(exc).__name__
                )
        record = {
            "entries": list(entries.values()),
            "failures": {
                **{
                    h: blocked[h]
                    for h, _ in publisher_search.routes(context)
                    if h in blocked
                },
                **failures,
            },
            "lookups": counts,
        }
        publish(manifest, json_bytes(record))
        return record

    def _saved_pdf(self, row, cutoff):
        if not re.fullmatch(r"[0-9a-f]{64}", row["sha256"]):
            raise CaseError("Invalid publisher object hash")
        raw = (self.directory / (row["sha256"] + ".pdf")).read_bytes()
        if {k: v for k, v in row.items() if k != "sha256"} != direct_edition(
            row["url"], cutoff, raw
        ):
            raise ValueError(
                "Unapproved publisher edition or changed publisher provenance"
            )
        return pdf_passages(row, raw)

    def __call__(self, jobs, cutoff):
        if self.task.cutoff != cutoff:
            raise ValueError("Gateway cutoff changed")
        if self.library is None:
            self.library = local_passages(cutoff, self.cache)
        passages = list(self.library)
        for job in jobs:
            found = self._archive_search(job, cutoff)
            passages.extend(archived_passages(found, cutoff))
            record = self._publisher_record(job, found, cutoff)
            for row in record["entries"]:
                passages.extend(self._saved_pdf(row, cutoff))
            self.health.append(
                {
                    "query": job.query,
                    "archive_sources": len(found["sources"]),
                    "direct_editions": len(record["entries"]),
                    "publisher_lookups": record["lookups"],
                    "failures": {**record["failures"], **found["service_failures"]},
                }
            )
        return passages
