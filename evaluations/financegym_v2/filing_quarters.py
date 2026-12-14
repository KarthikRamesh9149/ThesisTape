"""Quarterly XBRL facts tied to the period and filing date in EDGAR's accession index."""

import json
import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from http.client import HTTPException
from itertools import pairwise

from scripts.sol_baseline import fingerprint, json_bytes
from scripts.temporal_web import CONCEPTS, checked_doc, doc

ACCESSION = re.compile(r"\d{10}-\d{2}-\d{6}")
INSTANT = {
    "Assets",
    "CashAndCashEquivalentsAtCarryingValue",
    "LongTermDebtCurrent",
    "LongTermDebtNoncurrent",
    "CommonStocksIncludingAdditionalPaidInCapital",
}
FORMS = {"10-Q", "10-Q/A", "10-K", "10-K/A", "20-F", "20-F/A", "40-F", "40-F/A"}
REVENUE = {
    "Revenues",
    "SalesRevenueNet",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
}


def guidance_period(question):
    """Only a named fiscal-year sales bridge warrants an additional duration."""
    years = set(
        re.findall(r"\b(?:FY\s*|fiscal (?:year )?)(20\d\d)\b", question, re.IGNORECASE)
    )
    if (
        len(years) != 1
        or not re.search(r"\b(?:sales|revenues?)\b", question, re.IGNORECASE)
        or not re.search(
            r"\b(?:guidance|outlook|range|target|forecast)\b", question, re.IGNORECASE
        )
    ):
        return None
    half = re.search(
        r"\b(?:(?:first|second)[ -]half|[12]H|H[12]|six[ -]months?)\b",
        question,
        re.IGNORECASE,
    )
    nine = re.search(
        r"\b(?:fourth[ -]quarter|Q4|nine[ -]months?)\b", question, re.IGNORECASE
    )
    if bool(half) == bool(nine):
        return None
    return int(years.pop()), 2 if half else 3


def report_periods(http, cik, wanted, *, fiscal_starts=None, fiscal_quarters=None):
    """Verify each report end and find the preceding as-filed quarter boundary."""
    prefix = f"https://data.sec.gov/submissions/CIK{int(cik):010d}"
    index = json.loads(http(prefix + ".json", max_bytes=12_000_000))
    if str(index.get("cik", "")).lstrip("0") != cik:
        return {}
    resolved = {}
    boundaries = {}
    annual = {}
    last_filed = max(filed for _, filed, _ in wanted)
    first_filed = str(
        date.fromisoformat(min(filed for _, filed, _ in wanted)) - timedelta(days=245)
    )

    def read(rows):
        for key, end, primary in zip(
            zip(rows["accessionNumber"], rows["filingDate"], rows["form"], strict=True),
            rows["reportDate"],
            rows.get("primaryDocument", [None] * len(rows["reportDate"])),
            strict=True,
        ):
            _, filed, form = key
            if not end or form not in FORMS or not end <= filed <= last_filed:
                continue
            boundaries[end] = min(filed, boundaries.get(end, filed))
            if form in {"10-K", "10-K/A"}:
                annual[end] = min(filed, annual.get(end, filed))
            if key in wanted:
                if key in resolved and resolved[key] != (end, primary):
                    raise ValueError(
                        "EDGAR reported conflicting primary document metadata for one accession"
                    )
                resolved[key] = end, primary

    filings = index.get("filings", {})
    if "recent" not in filings:
        return {}
    read(filings["recent"])
    older = []
    for shard in filings.get("files", []):
        name = shard["name"]
        if (
            re.fullmatch(rf"CIK{int(cik):010d}-submissions-\d+\.json", name)
            and shard["filingFrom"] <= last_filed
            and shard["filingFrom"] <= shard["filingTo"]
        ):
            if shard["filingTo"] < first_filed:
                if fiscal_starts is not None and fiscal_quarters in {2, 3}:
                    older.append((shard["filingTo"], name))
                continue
            read(
                json.loads(
                    http(
                        f"https://data.sec.gov/submissions/{name}", max_bytes=12_000_000
                    )
                )
            )
    # Q3 can be filed more than 245 days after the annual report. Only
    # extend a YTD lookup if one older, trusted shard could supply that
    # missing boundary. Three verified quarters can span at most 300 days.
    if older:
        through, name = max(older)
        for (_, filed, form), (end, _) in resolved.items():
            if form not in {"10-Q", "10-Q/A"}:
                continue
            earliest = max(
                date.fromisoformat(end) - timedelta(days=100 * fiscal_quarters),
                date.fromisoformat(first_filed) - timedelta(days=120),
            ).isoformat()
            if through < earliest or any(
                earliest <= finish < end and published <= filed
                for finish, published in annual.items()
            ):
                continue
            try:
                extra = json.loads(
                    http(
                        f"https://data.sec.gov/submissions/{name}", max_bytes=12_000_000
                    )
                )
            except (OSError, HTTPException, json.JSONDecodeError):
                # Preserve the already verified quarter on an optional fetch failure.
                break
            read(extra)
            break
    periods = {}
    for key, (end, primary) in resolved.items():
        previous = max(
            (
                d
                for d, available in boundaries.items()
                if d < end and available <= key[1]
            ),
            default=None,
        )
        start = date.fromisoformat(previous) + timedelta(days=1) if previous else None
        if start and not 61 <= (date.fromisoformat(end) - start).days + 1 <= 121:
            start = None
        periods[key] = (str(start) if start else None, end, primary)
        if fiscal_starts is not None and start and key[2] in {"10-Q", "10-Q/A"}:
            last = max(
                (d for d, filed in annual.items() if d < end and filed <= key[1]),
                default=None,
            )
            if last:
                dates = sorted(
                    date.fromisoformat(d)
                    for d, filed in boundaries.items()
                    if last <= d <= end and filed <= key[1]
                )
                if all(80 <= (b - a).days <= 100 for a, b in pairwise(dates)):
                    fiscal_starts[key] = (
                        len(dates) - 1,
                        str(dates[0] + timedelta(days=1)),
                    )
    return periods


def quarterly_docs(
    http,
    cik,
    period,
    cutoff,
    *,
    ending=None,
    fiscal=True,
    calendar=False,
    latest=False,
    include_ytd=False,
):
    """Use fiscal labels in eligible filings, or an explicitly requested ending date/month."""
    if not re.fullmatch(r"[1-9]\d{0,9}", cik):
        return []
    year, quarter = period
    if latest and (ending or fiscal or calendar):
        raise ValueError("Latest report cannot replace a named period")
    earliest = (
        (date.fromisoformat(cutoff) - timedelta(days=183)).isoformat() if latest else ""
    )
    raw = http(
        f"https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json",
        max_bytes=50_000_000,
    )
    company = json.loads(raw, parse_float=Decimal)
    if str(company.get("cik", "")).lstrip("0") != cik:
        return []
    groups = defaultdict(list)
    for concept in CONCEPTS:
        units = (
            company.get("facts", {})
            .get("us-gaap", {})
            .get(concept, {})
            .get("units", {})
        )
        for unit, facts in units.items():
            for row in facts:
                acc, filed, form = (
                    row.get("accn", ""),
                    row.get("filed", ""),
                    row.get("form"),
                )
                end, start = row.get("end", ""), row.get("start")
                if (
                    not ACCESSION.fullmatch(acc)
                    or form not in FORMS
                    or not end
                    or not earliest <= end <= filed <= cutoff
                ):
                    continue
                if ending and not end.startswith(ending):
                    continue
                if fiscal and (
                    str(row.get("fy")) != str(year)
                    or row.get("fp")
                    not in ({"FY", "Q4"} if quarter == 4 else {f"Q{quarter}"})
                ):
                    continue
                if concept in INSTANT:
                    if start is not None:
                        continue
                elif not start:
                    continue
                value = row.get("val")
                if type(value) not in (int, Decimal) or not Decimal(value).is_finite():
                    continue
                groups[(acc, filed, form)].append(
                    (end, concept, unit, start or "", str(value))
                )
    if not groups:
        return []
    starts = (
        {} if include_ytd and fiscal and not calendar and quarter in {2, 3} else None
    )
    indexed = report_periods(
        http, cik, set(groups), fiscal_starts=starts, fiscal_quarters=quarter
    )
    documents = []
    if latest:
        # Never rank on today's company-facts frames or an amendment from after the cutoff.
        eligible = sorted({end for _, end, _ in indexed.values()}, reverse=True)[:2]
        indexed = {key: row for key, row in indexed.items() if row[1] in eligible}
    seen = set()
    for key, (reported_start, reported_end, primary) in sorted(
        indexed.items(),
        key=lambda item: (item[0][1], item[0][2].endswith("/A"), item[0][0]),
        reverse=True,
    ):
        acc, filed, form = key
        cells = defaultdict(set)
        cumulative = set()
        for end, tag, unit, start, value in groups[key]:
            if end != reported_end or (tag, unit, start, end) in seen:
                continue
            if (
                starts
                and starts.get(key) == (quarter, start)
                and tag in REVENUE
                and unit in {"USD", "EUR", "GBP", "CAD", "AUD", "JPY", "CNY"}
            ):
                cumulative.add((tag, unit, start, value))
                continue
            if start and start != reported_start:
                continue
            if (
                calendar
                and start
                and start != date(year, quarter * 3 - 2, 1).isoformat()
            ):
                continue
            cells[(tag, unit, start)].add(value)
        seen.update((*cell, reported_end) for cell in cells)
        seen.update(
            (tag, unit, start, reported_end) for tag, unit, start, _ in cumulative
        )
        rows = sorted(
            (tag, unit, start, next(iter(values)))
            for (tag, unit, start), values in cells.items()
            if len(values) == 1
        )
        if not rows:
            continue
        url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{acc}-index.htm"
        proof = {
            "accession": acc,
            "filed": filed,
            "cik": cik,
            "primary_document": primary if isinstance(primary, str) else "",
            "reported_end": reported_end,
            "form": form,
            "original_sha256": fingerprint(json_bytes([reported_end, rows])),
            "locator": f"Form {form}, financial statements for period ended {reported_end}",
        }
        lines = [
            f"{tag} = {value} {unit}; {'period ' + start + ' to ' if start else 'as of '}{reported_end}. SEC {form} filed {filed}."
            for tag, unit, start, value in rows
        ]
        documents.append(
            checked_doc(
                doc(
                    f"SEC {form}, accession {acc}", url, filed, "sec_xbrl", proof, lines
                ),
                cutoff,
            )
        )
        # Keep the quarter intact. Require the same revenue concept and currency in
        # the same filing and expose the cumulative fact with its own period label.
        if len(cumulative) == 1:
            tag, unit, start, value = next(iter(cumulative))
            if not any((t, u) == (tag, unit) for t, u, _, _ in rows):
                continue
            label = "first half" if quarter == 2 else "first nine months"
            scope = f"fiscal {year} {label} revenue, {start} to {reported_end}"
            stamp = {
                **proof,
                "original_sha256": fingerprint(
                    json_bytes([reported_end, sorted(cumulative)])
                ),
                "locator": f"Form {form}, {scope}",
            }
            line = f"{tag} = {value} {unit}; period {start} to {reported_end}. SEC {form} filed {filed}."
            documents.append(
                checked_doc(
                    doc(
                        f"SEC {form}, {scope}, accession {acc}",
                        url,
                        filed,
                        "sec_xbrl",
                        stamp,
                        [line],
                    ),
                    cutoff,
                )
            )
    return documents
