"""Retrieve dated SEC Form 4 rows for an identified issuer, including filing-level qualifications."""

import calendar
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from http.client import HTTPException
from xml.etree import ElementTree as ET

from scripts.disney_hulu_case import read_saved_file
from scripts.run_checkpoint import publish

from .evidence import Passage, clean, day, digest
from .filing_quarters import ACCESSION
from .issuer_releases import company_name

REGISTRY = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS = "https://data.sec.gov/submissions/"
ARCHIVES = "https://www.sec.gov/Archives/edgar/data/"
KIND = "sec_ownership"
TOPIC = re.compile(r"\binsiders?\b|\bform\s+4(?:/A)?\b|\b10b5[-–]1\b", re.IGNORECASE)
PRIMARY = re.compile(r"(?:xslF345X\d{2}/)?([\w-][\w.-]{0,140}\.xml)", re.ASCII)
MONTHS = "|".join(calendar.month_name[1:])
CODES = {
    "P": "open-market or private purchase",
    "S": "open-market or private sale",
    "M": "exercise or conversion",
    "A": "grant or award under Rule 16b-3",
    "F": "shares delivered or withheld for the exercise price or tax liability",
    "G": "gift",
    "C": "conversion",
    "D": "disposition to the issuer",
}
TABLES = (("nonDerivative", "I"), ("derivative", "II"))
MAX_FILINGS = 12


def window(question, cutoff):
    end = day(cutoff)
    dates = re.search(
        r"\b(?:from|between) (\d{4}-\d\d-\d\d) (?:to|and|through) (\d{4}-\d\d-\d\d)\b",
        question,
        re.IGNORECASE,
    )
    if dates:
        return day(dates[1]), min(day(dates[2]), end)
    m = re.search(
        rf"\b(?:in|during|for|throughout) ({MONTHS}) (20\d{{2}})\b",
        question,
        re.IGNORECASE,
    )
    if m:
        start = datetime.strptime(" ".join(m.groups()), "%B %Y").date()
        return start, min(
            end, start.replace(day=calendar.monthrange(start.year, start.month)[1])
        )
    m = re.search(
        r"\b(?:in|during|for) (?:calendar )?Q([1-4]) (20\d{2})\b",
        question,
        re.IGNORECASE,
    )
    if m:
        first = date(int(m[2]), int(m[1]) * 3 - 2, 1)
        last = first.month + 2
        return first, min(
            end, date(first.year, last, calendar.monthrange(first.year, last)[1])
        )
    # Interpret broad language as a search interval, never a claim about exact event dates.
    relative = re.search(r"\b(early|mid|late)[ -](20\d{2})\b", question, re.IGNORECASE)
    if relative:
        year = int(relative[2])
        month = {"early": 1, "mid": 5, "late": 9}[relative[1].casefold()]
        return date(year, month, 1), min(
            end, date(year, month + 3, calendar.monthrange(year, month + 3)[1])
        )
    return end - timedelta(days=89), end


def issuers(registry, titles, question):
    # Current names and tickers supply navigation only. Require the identity from the dated XML again.
    symbol = r"([A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)?)"
    symbols = [
        a or b
        for a, b in re.findall(
            r"\((?:(?:NYSE|NASDAQ)\s*:\s*)?" + symbol + r"\)|\$" + symbol + r"(?!\w)",
            question,
        )
    ]
    hints = list(dict.fromkeys([*symbols, *titles]))
    # Planners sometimes send a query without entity titles. Read an issuer named
    # in the question itself, while still requiring an exact, unambiguous registry match.
    proper = r"[A-Z][\w.&-]*(?:\s+[A-Z][\w.&-]*){0,4}"
    possessives = re.findall(r"\b(" + proper + r")[’']s\b", question)
    hints.extend(h for h in possessives if h not in hints)
    # Analysts' employers are not evidence of an insider trade by the subject.
    for match in re.finditer(r"\b(?:at|of|for|by|from|in) (" + proper + ")", question):
        h = match[1]
        if (
            not re.search(
                r"\b(?:analysts?|brokers?|advisers?|advisors?)\s*$",
                question[: match.start()],
                re.IGNORECASE,
            )
            and h not in hints
        ):
            hints.append(h)
    wanted = {h: set() for h in hints if h and len(h) <= 100}
    names = {h: company_name(h) for h in wanted}
    for row in registry.values():
        cik, ticker, name = (
            str(row["cik_str"]),
            row["ticker"],
            company_name(row["title"]),
        )
        if re.fullmatch(r"[1-9]\d{0,9}", cik):
            for hint, matches in wanted.items():
                if hint.replace(".", "-") == ticker or (name and names[hint] == name):
                    matches.add(cik)
    grouped = {}
    for hint, matches in wanted.items():
        if len(matches) == 1:
            grouped.setdefault(next(iter(matches)), []).append(hint)
    return list(grouped.items())[:2]


@dataclass(frozen=True)
class Filing:
    accession: str
    form: str
    filed: str
    available: str
    period: str
    primary: str

    def url(self, cik, *, raw=False):
        leaf = self.primary.rsplit("/", 1)[-1] if raw else self.primary
        return ARCHIVES + cik + "/" + self.accession.replace("-", "") + "/" + leaf


def filings(http, cik, start, end, cutoff):
    prefix = f"CIK{int(cik):010d}"
    index = json.loads(http(SUBMISSIONS + prefix + ".json", max_bytes=12_000_000))
    if str(index.get("cik", "")).lstrip("0") != cik:
        return []
    groups = index["filings"]
    sources = [groups["recent"]]
    for f in groups.get("files", []):
        if (
            f["filingFrom"] <= cutoff
            and str(start) <= f["filingTo"]
            and re.fullmatch(prefix + r"-submissions-\d+\.json", f["name"])
        ):
            sources.append(
                json.loads(http(SUBMISSIONS + f["name"], max_bytes=12_000_000))
            )
    seen, amendments = {}, {}
    for rows in sources:
        for acc, form, filed, accepted, period, primary in zip(
            *(
                rows[k]
                for k in (
                    "accessionNumber",
                    "form",
                    "filingDate",
                    "acceptanceDateTime",
                    "reportDate",
                    "primaryDocument",
                )
            ),
            strict=True,
        ):
            if (
                form not in {"4", "4/A"}
                or not (str(start) <= filed <= cutoff)
                or not period
                or period > str(end)
            ):
                continue
            if not ACCESSION.fullmatch(acc) or day(period) > day(filed):
                continue
            # A US evening filing can become public on the next UTC date.
            try:
                timestamp = datetime.fromisoformat(accepted)
            except (TypeError, ValueError):
                continue
            if timestamp.tzinfo is None:
                continue
            available = max(day(filed), timestamp.astimezone(UTC).date()).isoformat()
            if available > cutoff:
                continue
            if form == "4/A":
                stamp = timestamp.astimezone(UTC)
                amendments[period] = max(
                    amendments.get(period, (stamp, acc)), (stamp, acc)
                )
            if PRIMARY.fullmatch(primary):
                item = Filing(acc, form, filed, available, period, primary)
                if seen.setdefault(acc, item) != item:
                    raise ValueError("Conflicting SEC ownership accession metadata")
    # Multiple owners can file on one date. When amendments make this period ambiguous,
    # cite only its latest known correction; the sample makes no completeness claim.
    eligible = [
        f
        for f in seen.values()
        if f.period not in amendments or f.accession == amendments[f.period][1]
    ]
    return sorted(
        eligible, key=lambda f: (f.period, f.available, f.accession), reverse=True
    )[:MAX_FILINGS]


def number(node, path):
    value = node.findtext(path, "").strip()
    return value if re.fullmatch(r"(?:\d+(?:\.\d*)?|\.\d+)", value) else ""


def transactions(raw, filing, cik, hints, start, end):
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("Unexpected ownership XML declaration")
    root = ET.fromstring(raw)
    company = clean(root.findtext("issuer/issuerName", ""))
    ticker = clean(root.findtext("issuer/issuerTradingSymbol", "")).upper()
    if (
        root.tag != "ownershipDocument"
        or root.findtext("documentType") != filing.form
        or root.findtext("periodOfReport") != filing.period
        or root.findtext("issuer/issuerCik", "").lstrip("0") != cik
        or not company
        or not any(
            company_name(h) == company_name(company)
            or h.replace(".", "-") == ticker.replace(".", "-")
            for h in hints
        )
    ):
        return []
    persons, labels = [], []
    for node in root.findall("reportingOwner"):
        name = clean(node.findtext("reportingOwnerId/rptOwnerName", ""))
        if not name:
            return []
        rel = node.find("reportingOwnerRelationship")
        roles = (
            []
            if rel is None
            else [
                role
                for field, role in (
                    ("isDirector", "director"),
                    ("isTenPercentOwner", "ten percent owner"),
                    ("isOfficer", clean(rel.findtext("officerTitle", "")) or "officer"),
                )
                if rel.findtext(field, "").lower() in {"1", "true"}
            ]
        )
        persons.append(name)
        labels.append(name + (" (" + ", ".join(roles) + ")" if roles else ""))
    if not persons:
        return []
    owner = ", ".join(labels)
    plan = root.findtext("aff10b5One", "").lower() in {"1", "true"}
    notes = {
        n.get("id"): clean("".join(n.itertext()))
        for n in root.findall("footnotes/footnote")
    }
    result = []
    for tag, table in TABLES:
        for i, row in enumerate(root.findall(f"{tag}Table/{tag}Transaction"), 1):
            when = row.findtext("transactionDate/value", "")
            code = row.findtext("transactionCoding/transactionCode", "")
            size = number(row, "transactionAmounts/transactionShares/value")
            side = {"A": "acquired", "D": "disposed"}.get(
                row.findtext("transactionAmounts/transactionAcquiredDisposedCode/value")
            )
            security = clean(row.findtext("securityTitle/value", ""))
            if not (
                when
                and start <= day(when) <= end
                and when <= filing.filed
                and size
                and side
                and security
                and re.fullmatch("[A-Z]", code)
            ):
                continue
            # XML writers often pad whole share counts with trailing zeros. Make the exact
            # amount usable in the report without asking the writer to reformat a quoted literal.
            size = format(Decimal(size), ",f")
            if "." in size:
                size = size.rstrip("0").rstrip(".")
            title = f"{company} ({ticker}) — SEC Form {filing.form} insider transactions, {owner}"
            ownership = {"D": "direct", "I": "indirect"}.get(
                row.findtext("ownershipNature/directOrIndirectOwnership/value")
            )
            price = number(row, "transactionAmounts/transactionPricePerShare/value")
            text = f"Reporting owner{'s (joint filing)' if len(persons) > 1 else ''}: {owner}. {when}: {size} units of {security} {side}. Code {code} ({CODES.get(code, 'see the filed code and explanation')})."
            if price:
                text += f" Reported price per unit: {price}."
            if ownership:
                text += f" Ownership: {ownership}."
            if plan:
                text += " The Rule 10b5-1 checkbox is marked for the filing."
            refs = dict.fromkeys(n.get("id") for n in row.iter("footnoteId"))
            for key in refs:
                if note := notes.get(key):
                    text += f" [{key}] " + (
                        note if len(note) <= 360 else note[:357].rsplit(" ", 1)[0] + "…"
                    )
                if len(text) > 850:
                    break
            locator = f"Table {table}, {('non-derivative' if table == 'I' else 'derivative')} transaction {i}"
            url = filing.url(cik)
            passage = Passage(
                title, url, url, company, filing.available, KIND, locator, text
            )
            result.append((tuple(persons), table, code, when, passage))
    return result


def sample(rows, question, limit=24):
    words = set(re.findall(r"[a-z]{3,}", question.lower()))

    def rank(row):
        persons, table, code, when, p = row
        named = max(
            len(set(re.findall(r"[a-z]{3,}", person.lower())) & words)
            for person in persons
        )
        return (
            -named,
            -day(when).toordinal(),
            table,
            code,
            p.url,
            int(p.locator.rsplit(" ", 1)[-1]),
        )

    ranked = sorted(rows, key=rank)
    groups = defaultdict(list)
    for row in ranked:
        groups[row[:3]].append(row[-1])
    # Show different actions for a named owner before adding further tranches of the same trade.
    first = [g[0] for g in groups.values()]
    return list(dict.fromkeys([*first, *(r[-1] for r in ranked)]))[:limit]


def search(cik, hints, question, cutoff, http, xml, directory):
    start, end = window(question, cutoff)
    rows, receipts, failures = [], [], {}
    selected_filings = filings(http, cik, start, end, cutoff) if start <= end else []
    for filing in selected_filings:
        url = filing.url(cik, raw=True)
        try:
            raw = xml(url, max_bytes=2_000_000)
            found = transactions(raw, filing, cik, hints, start, end)
            if found:
                sha = digest(raw)
                path = directory / f"sec-ownership-{sha}.xml"
                if path.exists():
                    if digest(read_saved_file(path)) != sha:
                        raise ValueError("Saved SEC ownership document changed")
                else:
                    publish(path, raw)
                rows.extend(found)
                receipts.append(
                    {
                        "accession": filing.accession,
                        "filed": filing.filed,
                        "available": filing.available,
                        "raw_url": url,
                        "sha256": sha,
                    }
                )
        except (OSError, HTTPException, ValueError, ET.ParseError) as exc:
            failures[filing.accession] = getattr(exc, "code", type(exc).__name__)
    return sample(rows, question), {
        "source": "SEC Form 4",
        "cik": cik,
        "transaction_window": [str(start), str(end)],
        "filings_examined": len(selected_filings),
        "originals": receipts,
        "failures": failures,
    }
