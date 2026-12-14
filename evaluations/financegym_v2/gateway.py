"""Search the dated archive and admit first-party release PDFs discovered by their dated URL."""

import json
import re
from dataclasses import replace
from datetime import datetime, timedelta
from functools import lru_cache, partial
from http.client import HTTPException
from io import BytesIO
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from scripts.disney_hulu_case import CaseError
from scripts.focused_archive import FocusedArchive, anchored, check_source
from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes
from scripts.temporal_web import PublicHttp, article, candidates

from . import (
    cma_documents,
    duty_schedule,
    federal_register,
    filing_narrative,
    filing_quarters,
    issuer_events,
    issuer_releases,
    labour_tables,
    ownership,
    policy_documents,
    publisher_search,
    statcan_accounts,
    statcan_cpi,
    statcan_labour,
    stats_nz,
    tenders,
    trade_fact_sheets,
)
from .evidence import (
    GUIDANCE,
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
    if (
        lead := publisher_search.macro_lead(url, cutoff)
        or publisher_search.ppi_lead(url, cutoff)
        or labour_tables.release(url, cutoff)
    ):
        if not raw or not raw.startswith(b"%PDF-"):
            return None
        pages = PdfReader(BytesIO(raw)).pages
        if not pages:
            return None
        header = " ".join((pages[0].extract_text() or "").split())
        edition = publisher_search.macro_edition(url, cutoff, lead, header)
        if (
            edition
            and parts.hostname == publisher_search.FED
            and (
                len(pages) < 2
                or not publisher_search.projection_table(
                    lead, " ".join((pages[1].extract_text() or "").split())
                )
            )
        ):
            return None
        return edition
    if issuer_releases.pdf_route(url, cutoff):
        return issuer_releases.edition(url, cutoff, raw)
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


class UnreadableArchivePDF(ValueError):
    """One malformed optional document, isolated by the archive's per-link handler."""


def archive_fetch(http, url, **limits):
    # Keep the signed V1 parser intact. Raise a per-source error inside its
    # worker, before one broken PDF can discard parallel results for the query.
    raw = http(url, **limits)
    if raw.startswith(b"%PDF"):
        try:
            article(raw)
        except PyPdfError as exc:
            raise UnreadableArchivePDF("Invalid archived PDF") from exc
    return raw


def target_context(archive, result, question, cutoff):
    """Keep the short list following a guidance heading from an already verified capture."""
    if result["request"]["max_date"] != cutoff:
        raise ValueError("Unexpected guidance search date")
    if not GUIDANCE.search(question):
        return []
    sources = []
    seen = set()
    for item in result["sources"]:
        if item["kind"] != "wayback":
            continue
        row = check_source(item, cutoff)
        url = row["url"].partition("#:~:text=")[0]
        key = (url, row["proof"]["original_sha256"])
        if key in seen:
            continue
        seen.add(key)
        blocks = getattr(archive, "originals", {}).get(key, [])
        leads = []
        terms = {
            v.removesuffix("ies")[:6]
            for v in re.findall(r"[a-z]{4,}", question.lower())
            if v
            not in {
                "from",
                "this",
                "with",
                "will",
                "that",
                "given",
                "than",
                "year",
                "what",
                "they",
            }
        }
        for i, lead in enumerate(blocks):
            if len(lead) > 280 or not re.search(
                r"\b(?:targets? (?:to achieve|for)|guidance|outlook|expects?)\b",
                lead,
                re.IGNORECASE,
            ):
                continue
            group = [lead]
            for block in blocks[i + 1 : i + 5]:
                if len(block) > 250 or not re.search(r"\d", block):
                    break
                group.append(block)
            matched = {word for z in group[1:] for word in terms if word in z.lower()}
            if not matched:
                continue
            body = " ".join(group)
            leads.append(((len(matched), lead.endswith(":"), -len(body)), body))
        if leads:
            base = {
                **row,
                "url": url,
                "proof": {
                    k: v for k, v in row["proof"].items() if k != "passage_sha256"
                },
            }
            sources.append(anchored(base, max(leads)[1]))
        if len(sources) >= 3:
            break
    return archived_passages({"request": result["request"], "sources": sources}, cutoff)


class PublicGateway:
    def __init__(self, task, directory, edition_cache, *, http=None):
        self.task, self.directory, self.cache = task, Path(directory), edition_cache
        self.http = http or PublicHttp()
        if cma_documents.is_case(task.question):
            self.http = cma_documents.capture_reader(self.http)
        self.publisher_http = http or publisher_bytes
        self.directory_http = http or partial(
            publisher_bytes, accept="application/json"
        )
        self.sec_cache = {}
        self.sec_http = lru_cache(maxsize=4)(self.directory_http)
        self.ownership_registry = None
        self.tender_cache = {}
        self.announcement_cache = {}
        self.cpi_result = None
        self.labour_result = None
        self.ownership_cache = {}
        self.ownership_xml = http or partial(
            publisher_bytes, accept="application/xml,text/xml"
        )
        self.calendar_http = http or partial(publisher_bytes, accept="text/html")
        self.filing_html = lru_cache(maxsize=2)(self.calendar_http)
        self.unavailable_filings = set()
        self.cma_cache = {}
        self.policy_cache = {}
        self.federal_register_search = None
        self.trade_fact_sheets = None
        self.trade_sheet_http = http or trade_fact_sheets.fetch
        self.duty_captures = {}
        self.abs_captures = {}
        self.abs_approvals = None
        self.ons_captures = {}
        self.archive = FocusedArchive(
            task.cutoff,
            self.directory,
            question=task.question,
            http=self._read_archive,
        )
        self.library = None
        self.health = []
        self.publisher_attempts = {}
        self.snb_leads = None
        self.snb_failures = {}
        self.blocked_publishers = {}
        self.accounts_result = None
        self.nz_result = None
        self.workbook_http = http or partial(
            publisher_bytes,
            accept="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    def _read_archive(self, url, **limits):
        raw = archive_fetch(self.http, url, **limits)
        if (
            len(self.ons_captures) < 2
            and raw.startswith(b"%PDF-")
            and publisher_search._ons_period(
                self.task.question, url, self.task.cutoff, raw=True
            )
        ):
            self.ons_captures[url.replace("id_/https:", "/https:", 1)] = raw
        publisher_search.remember_abs_capture(
            self.abs_captures, url, raw, self.task.question, self.task.cutoff
        )
        # Only captures already read by the date-gated archive can supply a table.
        if (
            duty_schedule.TOPIC.search(self.task.question)
            and duty_schedule.ARCHIVE.fullmatch(url)
            and len(self.duty_captures) < 4
        ):
            self.duty_captures[url] = raw
        return raw

    def _archive_search(self, job, cutoff):
        options = {
            "max_date": cutoff,
            "titles": job.titles,
            "filing_terms": job.filing_terms,
            "limit": 9,
        }
        try:
            return self.archive.search(job.query, **options)
        except (*NETWORK_ERRORS, UnreadableArchivePDF, PyPdfError) as error:
            failure = getattr(error, "code", type(error).__name__)
        # A dated discovery receipt can remain usable when reopening its full text fails.
        # The caller checks every passage against the cutoff again before exposing it.
        try:
            result = self.archive.underlying.search(job.query, **options)
        except (*NETWORK_ERRORS, UnreadableArchivePDF, PyPdfError) as error:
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
        periods = publisher_search.cpi_rollover(self.task.question, cutoff)
        producer_month = publisher_search.ppi_period(self.task.question, cutoff)
        job_month = labour_tables.period(self.task.question)
        assessments = publisher_search.snb_periods(self.task.question, cutoff)
        request = [cutoff, job.query]
        series = publisher_search.statistical_series(self.task.question)
        if series:
            request.append({"statistical_release": series})
        if job_month:
            request.append({"openings_month": job_month.isoformat()})
        if producer_month:
            request.append({"ppi_month": producer_month.isoformat()})
        if periods:
            request.append(periods)
        if assessments:
            request.append({"snb_assessments": assessments})
        key = digest(json_bytes(request))
        manifest = self.directory / f"publishers-v4-{key}.json"
        if manifest.exists():
            return json.loads(manifest.read_bytes())
        entries, failures, counts = {}, {}, {}
        for prefix in ("publishers-v3-", "publishers-v2-", "publishers-"):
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
        fed_pages = []
        cpi_roles = set()

        def eligible(row, passages):
            host = urlsplit(row["url"]).hostname
            if job_month and host == publisher_search.LABOUR:
                if labour_tables.extract(passages, job_month, cutoff):
                    substantive_hosts.add(host)
                return
            if producer_month and host == publisher_search.LABOUR:
                if publisher_search.ppi_passages(passages, self.task.question, cutoff):
                    substantive_hosts.add(host)
                return
            if periods and host == publisher_search.LABOUR:
                role = publisher_search.cpi_role(row["url"], cutoff, periods)
                if role and any(
                    p.locator == "p. 4"
                    for p in publisher_search.cpi_release_passages(
                        passages, cutoff, periods
                    )
                ):
                    cpi_roles.add(role)
                if len(cpi_roles) == 2:
                    substantive_hosts.add(host)
                return
            if host == publisher_search.FED and publisher_search.wants_projections(
                context
            ):
                # A policy statement alone must not end a search for the SEP.
                fed_pages.extend(passages)
                passages = fed_pages
            if (end - day(row["date"])).days <= 14 and publisher_search.substantive(
                host, context, passages
            ):
                substantive_hosts.add(host)

        for row in entries.values():
            eligible(row, self._saved_pdf(row, cutoff))

        def try_url(url, stage):
            row = direct_edition(url, cutoff)
            if (
                not row
                and not bea_lead(url, cutoff)
                and not publisher_search.macro_lead(url, cutoff)
                and not labour_tables.release(url, cutoff)
                and not publisher_search.ppi_lead(url, cutoff)
                and not issuer_releases.pdf_route(url, cutoff)
            ):
                return False
            url = row["url"] if row else url
            if url in attempted or len(entries) >= 4:
                return False
            host = urlsplit(url).hostname
            if host == publisher_search.SNB and url not in (self.snb_leads or ()):
                return False
            if host in blocked or url in entries:
                return False
            if issue := labour_tables.release(url, cutoff):
                if (
                    not job_month
                    or not 50 <= (issue - job_month).days <= 70
                    or host in substantive_hosts
                ):
                    return False
            elif job_month and host == publisher_search.LABOUR:
                return False
            if release := publisher_search.ppi_lead(url, cutoff):
                reference = (release.replace(day=1) - timedelta(days=1)).replace(day=1)
                if reference != producer_month or host in substantive_hosts:
                    return False
            elif producer_month and host == publisher_search.LABOUR:
                return False
            if periods and host == publisher_search.LABOUR:
                role = publisher_search.cpi_role(url, cutoff, periods)
                if not role or role in cpi_roles:
                    return False
            attempted.add(url)
            if host != publisher_search.SNB or url not in self.publisher_attempts:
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
                if host == publisher_search.SNB:
                    self.snb_failures[host] = reason
                    self.publisher_attempts[url] = False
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
            except (OSError, HTTPException, ValueError, KeyError) as exc:
                failures[tag] = getattr(exc, "code", type(exc).__name__)
                return []

        if assessments:
            pair_key = digest(json_bytes([cutoff, assessments]))
            pair_file = self.directory / f"snb-assessments-{pair_key}.json"
            if self.snb_leads is None and pair_file.is_file():
                saved = json.loads(pair_file.read_bytes())["entries"]
                if len(saved) != 2 or not all(
                    urlsplit(row["url"]).netloc == publisher_search.SNB
                    and row["date"].startswith(period)
                    for row, period in zip(saved, assessments, strict=True)
                ):
                    raise ValueError("Wrong Swiss assessment pair")
                for row in saved:
                    self._saved_pdf(row, cutoff)
                    self.publisher_attempts[row["url"]] = row
                self.snb_leads = tuple(row["url"] for row in saved)
            if self.snb_leads is None:
                counts["snb_index"] = 1
                self.snb_leads = ()
                try:
                    index = self.calendar_http(
                        publisher_search.SNB_INDEX, max_bytes=1_000_000
                    )
                    self.snb_leads = publisher_search.snb_links(
                        index, assessments, cutoff
                    )
                except (OSError, HTTPException, ValueError) as exc:
                    self.snb_failures["snb_index"] = getattr(
                        exc, "code", type(exc).__name__
                    )
            for url in self.snb_leads:
                try_url(url, "snb_assessment")
            if (
                len(self.snb_leads) == 2
                and all(url in entries for url in self.snb_leads)
                and not pair_file.exists()
            ):
                publish(
                    pair_file,
                    json_bytes({"entries": [entries[url] for url in self.snb_leads]}),
                )
            failures.update(self.snb_failures)

        if series:
            # A dated release must pass direct_edition, metadata and page verification.
            # The existing cache is private to this question and cutoff.
            for url in publisher_search.statistical_leads(self.task.question, cutoff):
                if publisher_search.LABOUR in blocked:
                    break
                try_url(url, "release_calendar")
                if url in entries:
                    break
        for url in [
            *search(query, "publisher_discovery"),
            *(s.get("proof", {}).get("original_url", "") for s in found["sources"]),
        ]:
            if len(attempted) >= 4:
                break
            try_url(url, "public_search")
        company = issuer_releases.issuer(context)
        if company in {"Amazon", "ASML"}:
            try:
                period = issuer_releases.quarter(context)
                for lead in issuer_releases.leads(
                    company, period, end, self.calendar_http
                ):
                    if urlsplit(lead).hostname in blocked:
                        break
                    try_url(lead, "issuer_release")
                    if lead in entries:
                        break
            except (OSError, HTTPException, ValueError, KeyError) as exc:
                failures["issuer_release_index"] = getattr(
                    exc, "code", type(exc).__name__
                )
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
            calendar_query = (
                self.task.question
                if (periods or producer_month or job_month)
                and host == publisher_search.LABOUR
                else context
            )
            for url in publisher_search.calendar_urls(host, calendar_query, end):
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
            except (OSError, HTTPException, ValueError, KeyError) as exc:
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
        if urlsplit(row["url"]).hostname == publisher_search.SNB and not row[
            "date"
        ].startswith(publisher_search.snb_periods(self.task.question, cutoff)):
            raise ValueError("Swiss assessment outside the specified comparison")
        if not re.fullmatch(r"[0-9a-f]{64}", row["sha256"]):
            raise CaseError("Invalid publisher object hash")
        raw = (self.directory / (row["sha256"] + ".pdf")).read_bytes()
        if {k: v for k, v in row.items() if k != "sha256"} != direct_edition(
            row["url"], cutoff, raw
        ):
            raise ValueError(
                "Unapproved publisher edition or changed publisher provenance"
            )
        passages = pdf_passages(row, raw)
        if labour_tables.release(row["url"], cutoff):
            return labour_tables.extract(
                passages, labour_tables.period(self.task.question), cutoff
            )
        if publisher_search.ppi_lead(row["url"], cutoff):
            return publisher_search.ppi_passages(passages, self.task.question, cutoff)
        if row["url"].startswith(
            f"https://{publisher_search.LABOUR}{publisher_search.CPI_PATH}"
        ) and (periods := publisher_search.cpi_rollover(self.task.question, cutoff)):
            return publisher_search.cpi_release_passages(passages, cutoff, periods)
        return passages

    def _cpi(self, cutoff):
        if self.cpi_result is None:
            self.cpi_result = self._monthly_release(
                cutoff, statcan_cpi, "consumer-prices"
            )
        return self.cpi_result

    def _labour(self, cutoff):
        if self.labour_result is None:
            self.labour_result = self._monthly_release(
                cutoff, statcan_labour, "labour-force"
            )
        return self.labour_result

    def _monthly_release(self, cutoff, series, label):
        found, failures = [], {}
        for period, urls in series.release_groups(self.task.question, day(cutoff)):
            manifest = self.directory / f"{label}-{period[0]}-{period[1]}-{cutoff}.json"
            if manifest.is_file():
                row = json.loads(manifest.read_bytes())
                if row["url"] not in urls:
                    raise CaseError(
                        "Saved monthly release URL differs from requested vintage"
                    )
                saved = self._saved_pdf(row, cutoff)
                if series.cover_period(saved) != period:
                    raise CaseError("Saved release differs from requested month")
                found.extend(saved)
                continue
            for url in urls:
                row = direct_edition(url, cutoff)
                if row is None:
                    continue
                try:
                    raw = self.publisher_http(url, max_bytes=3_000_000)
                    row["sha256"] = digest(raw)
                    pages = pdf_passages(row, raw)
                    if series.cover_period(pages) != period:
                        continue
                except (
                    OSError,
                    HTTPException,
                    ValueError,
                    RuntimeError,
                    PyPdfError,
                ) as exc:
                    reason = getattr(exc, "code", type(exc).__name__)
                    if reason not in (404, 410):
                        failures[url] = reason
                    if reason in (403, 429) or isinstance(
                        exc, (TimeoutError, ConnectionError)
                    ):
                        return found, failures
                    continue
                publish(self.directory / (row["sha256"] + ".pdf"), raw)
                publish(manifest, json_bytes(row))
                self.publisher_attempts[url] = row
                found.extend(pages)
                break
        return found, failures

    def _accounts(self, cutoff):
        if self.accounts_result is not None:
            return self.accounts_result
        passages, failures = [], {}
        for period, urls in statcan_accounts.release_groups(
            self.task.question, day(cutoff)
        ):
            manifest = (
                self.directory
                / f"statcan-accounts-{period[0]}-Q{period[1]}-{cutoff}.json"
            )
            if manifest.is_file():
                row = json.loads(manifest.read_bytes())
                if row["url"] not in urls:
                    raise ValueError(
                        "Saved national accounts URL differs from the dated series"
                    )
                saved = self._saved_pdf(row, cutoff)
                if statcan_accounts.cover_period(saved) != period:
                    raise ValueError(
                        "Saved national accounts cover differs from requested quarter"
                    )
                passages.extend(statcan_accounts.search_passages(saved))
                continue
            for url in urls:
                row = direct_edition(url, cutoff)
                try:
                    raw = self.publisher_http(url, max_bytes=3_000_000)
                    row["sha256"] = digest(raw)
                    pages = pdf_passages(row, raw)
                    if statcan_accounts.cover_period(pages) != period:
                        continue
                except (
                    OSError,
                    HTTPException,
                    ValueError,
                    RuntimeError,
                    PyPdfError,
                ) as exc:
                    reason = getattr(exc, "code", type(exc).__name__)
                    if reason not in (404, 410):
                        failures[url] = reason
                    if reason in (403, 429) or isinstance(
                        exc, (TimeoutError, ConnectionError)
                    ):
                        self.accounts_result = passages, failures
                        return self.accounts_result
                    continue
                publish(self.directory / (row["sha256"] + ".pdf"), raw)
                publish(manifest, json_bytes(row))
                self.publisher_attempts[url] = row
                passages.extend(statcan_accounts.search_passages(pages))
                break
        self.accounts_result = passages, failures
        return self.accounts_result

    def _policy_history(self, current, cutoff):
        if current in self.policy_cache:
            return self.policy_cache[current]
        manifest = self.directory / f"policy-history-{current}.json"
        if manifest.is_file():
            record = json.loads(manifest.read_bytes())
            past = []
            for row in record["entries"]:
                if row["available"] >= current:
                    raise ValueError(
                        "Policy history must precede the current statement"
                    )
                past.extend(
                    policy_documents.excerpts(
                        self._saved_pdf(row, cutoff), day(current)
                    )
                )
            self.policy_cache[current] = past, record["failures"]
            return self.policy_cache[current]
        dates = policy_documents.period_dates(
            lambda url: self.calendar_http(url, max_bytes=1_500_000), day(current)
        )
        past, failures, entries = [], {}, []
        for dt in dates:
            url = policy_documents.statement_url(dt)
            try:
                row = direct_edition(url, cutoff)
                raw = self.publisher_http(url, max_bytes=3_000_000)
                row["sha256"] = digest(raw)
                excerpts = policy_documents.excerpts(
                    pdf_passages(row, raw), day(current)
                )
                if excerpts:
                    publish(self.directory / (row["sha256"] + ".pdf"), raw)
                    entries.append(row)
                    past.extend(excerpts)
            except (
                OSError,
                HTTPException,
                ValueError,
                RuntimeError,
                PyPdfError,
            ) as error:
                failures[url] = getattr(error, "code", type(error).__name__)
                if failures[url] in (403, 429):
                    break
        # A subsequent process can re-open every original and recheck its date and hash.
        # Leave transiently incomplete lookups eligible for recovery on a new run.
        if not failures and entries:
            publish(manifest, json_bytes({"entries": entries, "failures": failures}))
        self.policy_cache[current] = past, failures
        return past, failures

    def _quarterly_filing(self, job, cutoff):
        text = self.task.question + " " + job.query
        end = day(cutoff)
        # A follow-up can request a comparison quarter different from the opening question.
        source = job.query if issuer_releases.quarter(job.query) else self.task.question
        period = issuer_releases.quarter(source)
        bridge = filing_quarters.guidance_period(self.task.question)
        if (
            bridge
            and re.search(r"\b(?:sales|revenues?)\b", job.query, re.IGNORECASE)
            and not re.search(
                r"\b(?:calendar|Q[1-4]|quarter)\b", job.query, re.IGNORECASE
            )
            and set(re.findall(r"\b(?:FY\s*)?(20\d\d)\b", job.query, re.IGNORECASE))
            <= {str(bridge[0])}
            and not issuer_releases.specified_ending(source)
            and not re.search(r"\bcalendar\b", source, re.IGNORECASE)
        ):
            # A prospective Q4 in the question is not the filing period
            # of a follow-up explicitly looking for nine months of actuals.
            half = re.search(
                r"\b(?:first[ -]half|H1|1H|(?:six|6)[ -]months?)\b",
                job.query,
                re.IGNORECASE,
            )
            nine = re.search(
                r"\b(?:(?:nine|9)[ -]months?|9M)\b", job.query, re.IGNORECASE
            )
            requested = half if bridge[1] == 2 else nine
            conflicting = nine if bridge[1] == 2 else half
            if not conflicting and (
                not period or (requested and period[0] == bridge[0])
            ):
                period = bridge
        financial = issuer_releases.METRICS.search(text) or re.search(
            r"\b(?:assets?|cash|debt|equity|EPS|capital expenditure|R&D)\b",
            text,
            re.IGNORECASE,
        )
        qualitative = filing_narrative.ANALYSIS.search(text)
        if not (financial or qualitative) or not job.titles:
            return []
        ending = issuer_releases.specified_ending(source)
        latest = not period
        if latest:
            if (
                not financial
                or ending
                or re.search(r"\b(?:19|20)\d\d\b", text)
                or re.search(
                    r"\b(?:Q[1-4]|FY\s*\d+|annual|year ended|(?:first|second|third|fourth)[ -]quarter)\b",
                    text,
                    re.IGNORECASE,
                )
            ):
                return []
            period = (end.year, (end.month - 1) // 3 + 1)
            # As-of background only. Do not substitute a current filing for named historical data.
            qualitative = False
        calendar = bool(
            re.search(r"\bcalendar\s+(?:year|quarter|Q[1-4])\b", source, re.IGNORECASE)
        )
        if latest and calendar:
            return []
        if calendar and not ending:
            ending = str(issuer_releases.quarter_end(*period))
        fiscal = (
            not latest
            and not calendar
            and (
                not ending
                or bool(re.search(r"\b(?:fiscal|FY\s*20\d\d)\b", source, re.IGNORECASE))
            )
        )
        key = (period, ending, fiscal, calendar, latest, tuple(job.titles), cutoff)
        if key not in self.sec_cache:
            identity = issuer_releases.frame_issuer(
                self.sec_http, period, job.titles, end
            )
            title, filings = "", []
            if identity:
                cik, title = identity
                filings = filing_quarters.quarterly_docs(
                    self.sec_http,
                    cik,
                    period,
                    cutoff,
                    ending=ending,
                    fiscal=fiscal,
                    calendar=calendar,
                    latest=latest,
                    include_ytd=period == bridge,
                )
            self.sec_cache[key] = title, filings
        title, filings = self.sec_cache[key]
        passages = archived_passages(
            {"request": {"max_date": cutoff}, "sources": filings}, cutoff
        )
        narrative_periods = set()
        for filing in filings if qualitative else ():
            period_end = filing["proof"]["reported_end"]
            if period_end in narrative_periods:
                continue
            # Filings are newest first. An amendment can supersede the original discussion.
            narrative_periods.add(period_end)
            url = filing_narrative.locator(filing["proof"])
            if not url or url in self.unavailable_filings:
                continue
            try:
                passages.extend(
                    filing_narrative.evidence(
                        filing,
                        self.filing_html,
                        job.query,
                        self.task.question,
                        cutoff,
                        job.filing_terms,
                    )
                )
            except (OSError, HTTPException, ValueError, KeyError) as exc:
                self.unavailable_filings.add(url)
                self.health.append(
                    {
                        "source": "SEC primary document",
                        "failures": {url: getattr(exc, "code", type(exc).__name__)},
                    }
                )
        return [
            replace(p, title=f"{title} — {p.title}", publisher=title) for p in passages
        ]

    def __call__(self, jobs, cutoff):
        if self.task.cutoff != cutoff:
            raise ValueError("Gateway cutoff changed")
        if self.library is None:
            self.library = local_passages(cutoff, self.cache)
        duty_seen = set()
        passages = list(self.library)
        if jobs and stats_nz.series(self.task.question):
            if self.nz_result is None:
                self.nz_result = stats_nz.search(
                    self.task.question, cutoff, self.directory, self.workbook_http
                )
            workbooks, proof = self.nz_result
            passages.extend(workbooks)
            self.health.append(proof)
        if jobs and statcan_accounts.relevant(self.task.question):
            accounts, errors = self._accounts(cutoff)
            passages.extend(accounts)
            self.health.append(
                {
                    "source": "Statistics Canada quarterly expenditure accounts",
                    "direct_editions": len({p.edition for p in accounts}),
                    "failures": errors,
                }
            )
        if jobs and statcan_labour.relevant(self.task.question):
            labour, errors = self._labour(cutoff)
            passages.extend(labour)
            self.health.append(
                {
                    "source": "Statistics Canada Labour Force Survey",
                    "direct_editions": len({p.edition for p in labour}),
                    "failures": errors,
                }
            )
        if jobs and statcan_cpi.relevant(self.task.question):
            prices, failures = self._cpi(cutoff)
            passages.extend(prices)
            self.health.append(
                {
                    "source": "Statistics Canada monthly CPI",
                    "direct_editions": len({p.edition for p in prices}),
                    "failures": failures,
                }
            )
        for route, lookup, enabled in (
            (
                issuer_events,
                self.announcement_cache,
                issuer_events.relevant(self.task.question),
            ),
            (tenders, self.tender_cache, tenders.TOPIC.search(self.task.question)),
        ):
            if not jobs or not enabled:
                continue
            titles = tuple(dict.fromkeys(t for job in jobs for t in job.titles))
            if route is issuer_events:
                titles = issuer_events.hints(titles, self.task.question)
                # Without a name or ticker the registry cannot supply an eligible exhibit.
                if not titles and not re.search(r"\$[A-Z]|\([A-Z]", self.task.question):
                    continue
            if self.ownership_registry is None:
                try:
                    self.ownership_registry = json.loads(
                        self.directory_http(ownership.REGISTRY, max_bytes=3_000_000)
                    )
                except (OSError, HTTPException, ValueError) as exc:
                    self.health.append(
                        {
                            "source": route.SOURCE,
                            "originals": [],
                            "failures": {
                                "directory": getattr(exc, "code", type(exc).__name__)
                            },
                        }
                    )
            if self.ownership_registry:
                for cik, _ in ownership.issuers(
                    self.ownership_registry, titles, self.task.question
                ):
                    try:
                        if cik not in lookup:
                            lookup[cik] = route.search(
                                cik,
                                self.task.question,
                                cutoff,
                                self.sec_http,
                                self.filing_html,
                                self.directory,
                            )
                        found, receipt = lookup[cik]
                        passages.extend(found)
                        self.health.append(receipt)
                    except (OSError, HTTPException, KeyError, ValueError) as exc:
                        if isinstance(exc, CaseError):
                            raise
                        self.health.append(
                            {
                                "source": route.SOURCE,
                                "originals": [],
                                "failures": {
                                    "lookup": getattr(exc, "code", type(exc).__name__)
                                },
                            }
                        )
        if jobs and ownership.TOPIC.search(self.task.question):
            titles = tuple(dict.fromkeys(t for job in jobs for t in job.titles))
            try:
                if self.ownership_registry is None:
                    self.ownership_registry = json.loads(
                        self.directory_http(ownership.REGISTRY, max_bytes=3_000_000)
                    )
                for cik, hints in ownership.issuers(
                    self.ownership_registry, titles, self.task.question
                ):
                    key = (cik, tuple(hints))
                    if key not in self.ownership_cache:
                        self.ownership_cache[key] = ownership.search(
                            cik,
                            hints,
                            self.task.question,
                            cutoff,
                            self.sec_http,
                            self.ownership_xml,
                            self.directory,
                        )
                    found, health = self.ownership_cache[key]
                    passages.extend(found)
                    self.health.append(health)
            except (OSError, HTTPException, ValueError, KeyError) as exc:
                self.health.append(
                    {
                        "source": "SEC Form 4 directory",
                        "failures": {
                            "lookup": getattr(exc, "code", type(exc).__name__)
                        },
                    }
                )
        if jobs and federal_register.search_term(self.task.question):
            if self.trade_fact_sheets is None:
                self.trade_fact_sheets = trade_fact_sheets.search(
                    self.task.question, cutoff, self.trade_sheet_http, self.directory
                )
            sheets, originals, problems = self.trade_fact_sheets
            passages.extend(sheets)
            self.health.append(
                {
                    "source": trade_fact_sheets.HEALTH,
                    "reader_version": trade_fact_sheets.READER_VERSION,
                    "question": self.task.question,
                    "direct_editions": len(originals),
                    "originals": originals,
                    "failures": problems,
                }
            )
            if self.federal_register_search is None:
                try:
                    self.federal_register_search = federal_register.search(
                        self.task.question,
                        cutoff,
                        self.directory,
                        self.directory_http,
                        self.publisher_http,
                    )
                except (OSError, HTTPException, ValueError, KeyError) as exc:
                    self.federal_register_search = (
                        [],
                        {"federal_register": getattr(exc, "code", type(exc).__name__)},
                    )
            official, errors = self.federal_register_search
            passages.extend(official)
            self.health.append(
                {
                    "source": "Federal Register",
                    "direct_editions": len({p.edition for p in official}),
                    "failures": errors,
                }
            )
        for job in jobs:
            found = self._archive_search(job, cutoff)
            passages.extend(archived_passages(found, cutoff))
            if self.ons_captures:
                passages.extend(
                    publisher_search.ons_retail_context(
                        self.ons_captures, found, self.task.question, cutoff
                    )
                )
            passages.extend(
                publisher_search.abs_release_context(
                    self.archive, self.abs_captures, found, self.task.question, cutoff
                )
            )
            passages.extend(
                target_context(self.archive, found, self.task.question, cutoff)
            )
            if self.duty_captures:
                passages.extend(
                    duty_schedule.collect(
                        found,
                        self.duty_captures,
                        cutoff,
                        self.directory,
                        duty_seen,
                        self.health,
                    )
                )
            record = self._publisher_record(job, found, cutoff)
            for row in record["entries"]:
                passages.extend(self._saved_pdf(row, cutoff))
            filing_failures = {}
            if policy_documents.relevant(self.task.question):
                current = max(
                    (
                        p.available
                        for p in passages
                        if policy_documents.edition_day(p, day(cutoff))
                    ),
                    default=None,
                )
                if current:
                    try:
                        previous, problems = self._policy_history(current, cutoff)
                        passages.extend(previous)
                        filing_failures.update(problems)
                    except (OSError, HTTPException, ValueError) as exc:
                        filing_failures["policy_calendar"] = getattr(
                            exc, "code", type(exc).__name__
                        )
            if not record["entries"]:
                try:
                    passages.extend(self._quarterly_filing(job, cutoff))
                except (OSError, HTTPException, ValueError, KeyError) as exc:
                    filing_failures["quarterly_filing"] = getattr(
                        exc, "code", type(exc).__name__
                    )
            self.health.append(
                {
                    "query": job.query,
                    "archive_sources": len(found["sources"]),
                    "direct_editions": len(record["entries"]),
                    "publisher_lookups": record["lookups"],
                    "failures": {
                        **record["failures"],
                        **found["service_failures"],
                        **filing_failures,
                    },
                }
            )
        if jobs and publisher_search.approval_periods(self.task.question):
            if self.abs_approvals is None:
                self.abs_approvals = publisher_search.approval_search(
                    self.task.question,
                    cutoff,
                    self.abs_captures,
                    self.directory,
                    self.http,
                )
            rows, proof = self.abs_approvals
            passages.extend(rows)
            self.health.append(proof)
        if jobs and federal_register.search_term(self.task.question):
            verified, problems = federal_register.archived_documents(
                passages,
                self.task.question,
                cutoff,
                self.directory,
                self.publisher_http,
            )
            known = set(passages)
            passages.extend(p for p in verified if p not in known)
            self.health.append(
                {
                    "source": "Federal Register archived notice links",
                    "direct_editions": len({p.edition for p in verified}),
                    "failures": problems,
                }
            )
        if jobs and re.search(
            r"\b(?:CMA|Competition and Markets Authority)\b",
            self.task.question,
            re.IGNORECASE,
        ):
            attachments, errors = cma_documents.documents(
                passages, self.task.question, cutoff, self.http, self.cma_cache
            )
            passages.extend(attachments)
            self.health.append(
                {
                    "source": "UK CMA archived decisions",
                    "direct_editions": len(
                        {p.edition for p in attachments if p.kind == "publisher_pdf"}
                    ),
                    "announcement_paragraphs": sum(
                        p.kind == "wayback" for p in attachments
                    ),
                    "failures": errors,
                }
            )
        return passages
