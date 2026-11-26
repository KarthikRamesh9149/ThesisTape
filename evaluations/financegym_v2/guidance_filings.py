"""Locate original earnings exhibits using dated EDGAR filing and acceptance records."""

import json
import re
from datetime import UTC, datetime
from html import unescape
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from scripts.retrieval_archive import VisibleText

from .evidence import clean, day, digest
from .filing_quarters import ACCESSION

DIRECTORY = "https://data.sec.gov/submissions/"
ARCHIVES = "https://www.sec.gov/Archives/edgar/data/"
LEAF = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,145}\.html?", re.IGNORECASE)


def candidates(cik, start, cutoff, get):
    """Return only the dated 8-Ks reporting earnings. The directory itself is never evidence."""
    day(start)
    day(cutoff)
    if not re.fullmatch(r"[1-9]\d{0,9}", cik):
        raise ValueError("Invalid SEC issuer identity")
    prefix = f"CIK{int(cik):010d}"
    data = json.loads(get(DIRECTORY + prefix + ".json", max_bytes=12_000_000))
    if str(data["cik"]).lstrip("0") != cik:
        raise ValueError("SEC submissions directory returned another issuer")
    filings = data["filings"]
    groups = [filings["recent"]]
    for shard in filings.get("files", []):
        if (
            shard["filingFrom"] <= cutoff
            and shard["filingTo"] >= start
            and re.fullmatch(prefix + r"-submissions-\d+\.json", shard["name"])
        ):
            groups.append(
                json.loads(get(DIRECTORY + shard["name"], max_bytes=12_000_000))
            )
    found = {}
    for g in groups:
        for acc, form, filed, stamp, items in zip(
            *(
                g[k]
                for k in (
                    "accessionNumber",
                    "form",
                    "filingDate",
                    "acceptanceDateTime",
                    "items",
                )
            ),
            strict=True,
        ):
            if (
                form != "8-K"
                or "2.02" not in re.findall(r"\d+\.\d+", items)
                or not start <= filed <= cutoff
            ):
                continue
            if not ACCESSION.fullmatch(acc):
                raise ValueError("Invalid earnings accession")
            ts = datetime.fromisoformat(stamp)
            if ts.tzinfo is None:
                raise ValueError("Missing timezone in SEC submissions timestamp")
            available = max(filed, ts.astimezone(UTC).date().isoformat())
            if available <= cutoff:
                row = {
                    "cik": cik,
                    "accession": acc,
                    "filed": filed,
                    "submissions_available": available,
                }
                if acc in found and found[acc] != row:
                    raise ValueError("Conflicting metadata for earnings accession")
                found[acc] = row
    return sorted(
        found.values(), key=lambda r: (r["filed"], r["accession"]), reverse=True
    )


def url_base(row):
    return ARCHIVES + row["cik"] + "/" + row["accession"].replace("-", "") + "/"


def original(row, cutoff, get):
    day(cutoff)
    if not re.fullmatch(r"[1-9]\d{0,9}", row["cik"]) or not ACCESSION.fullmatch(
        row["accession"]
    ):
        raise ValueError("Invalid EDGAR issuer or accession")
    day(row["filed"])
    day(row["submissions_available"])
    if max(row["filed"], row["submissions_available"]) > cutoff:
        return None
    base = url_base(row)
    index_url = base + row["accession"] + "-index.htm"
    raw = get(index_url, max_bytes=600_000)
    header = clean(" ".join(VisibleText(raw).parts))
    filing = re.search(r"\bFiling Date (\d{4}-\d{2}-\d{2})\b", header)
    accepted = re.search(r"\bAccepted (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\b", header)
    if (
        not filing
        or not accepted
        or filing[1] != row["filed"]
        or row["accession"] not in header
    ):
        raise ValueError(
            "Earnings accession or filing date differs from the EDGAR index"
        )
    received = (
        datetime.fromisoformat(accepted[1])
        .replace(tzinfo=ZoneInfo("America/New_York"))
        .astimezone(UTC)
    )
    available = max(
        row["submissions_available"], row["filed"], received.date().isoformat()
    )
    if available > cutoff:
        return None
    links = set()
    for tr in re.findall(
        r"<tr\b[^>]*>.*?</tr>",
        raw.decode("utf-8", errors="replace"),
        re.IGNORECASE | re.DOTALL,
    ):
        if not re.search(r">\s*EX-99(?:\.0?1)?\s*<", tr, re.IGNORECASE):
            continue
        for href in re.findall(
            r'<a\b[^>]*?\bhref=["\']([^"\']+)["\']', tr, re.IGNORECASE
        ):
            url = urljoin(index_url, unescape(href))
            if url.startswith(base) and LEAF.fullmatch(url[len(base) :]):
                links.add(url)
    if len(links) != 1:
        return None
    return {
        **row,
        "available": available,
        "accepted_utc": received.isoformat(),
        "url": links.pop(),
        "index_url": index_url,
        "index_sha256": digest(raw),
    }
