"""Retrieve dated SEC Form 4 rows for an identified issuer, including filing-level qualifications."""

import calendar
import json
import re
import unicodedata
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
READER_VERSION = 2
MONTHS = "|".join(calendar.month_name[1:])
# A dated trade need not use the word insider or give the officer's title.
DATED_TRADE = re.compile(
    rf"\b(?:(\d{{1,2}}) ({MONTHS})|({MONTHS}) (\d{{1,2}}),?) (20\d{{2}}) "
    r"(?:(?:share|stock) (?:sales?|purchases?)|(?:stock )?option exercises?)\b",
    re.IGNORECASE,
)
TOPIC = re.compile(
    DATED_TRADE.pattern + "|"
    r"\binsiders?\b|\bform\s+4(?:/A)?\b|\b10b5[-–]1\b"
    r"|\b(?:trading plan|(?:stock|share) (?:sales?|purchases?) (?:disclosed|reported|filed))\b"
    r"|\b(?:director|founder|executive|CEO|CFO|chair(?:man|woman)?)\b[^?.]{0,75}\b(?:(?:share|stock) (?:sale|purchase)s?|sold|bought)\b",
    re.IGNORECASE,
)
PRIMARY = re.compile(r"(?:xslF345X\d{2}/)?([\w-][\w.-]{0,140}\.xml)", re.ASCII)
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
ROLE_NAMES = (
    re.compile(r"\b(?:CEO|chief executive officer)\b", re.IGNORECASE),
    re.compile(r"\b(?:CFO|chief financial officer)\b", re.IGNORECASE),
)
TRADE = re.compile(
    r"\b(?P<sale>sold|sales?(?= of\b)|(?:reported|disclosed|made) (?:an? )?(?:stock |share |open.market )?sale)\b"
    r"|\b(?P<purchase>bought|purchased|purchase of|(?:reported|disclosed|made) (?:an? )?purchase)\b",
    re.IGNORECASE,
)
OFFICERS = re.compile(
    r"\b(?:C(?:EO|FO|OO|TO|IO)|chief \w+ officer|officers?|executives?|management)\b",
    re.IGNORECASE,
)


_SEASONS = {"early": 1, "mid": 5, "late": 9}
_PERIOD = rf"({MONTHS}|early|mid|late)[ -](20\d{{2}})"


def _month_span(name, year):
    start = _SEASONS.get(name.lower())
    if start:
        last = start + 3
    else:
        start = last = datetime.strptime(name, "%B").month
    y = int(year)
    return date(y, start, 1), date(y, last, calendar.monthrange(y, last)[1])


def window(question, cutoff):
    end = day(cutoff)
    dates = re.search(
        r"\b(?:from|between) (\d{4}-\d\d-\d\d) (?:to|and|through) (\d{4}-\d\d-\d\d)\b",
        question,
        re.IGNORECASE,
    )
    if dates:
        return day(dates[1]), min(day(dates[2]), end)
    interval = re.search(
        rf"\b(?:from|between) {_PERIOD} (?:and|through|to) {_PERIOD}\b",
        question,
        re.IGNORECASE,
    )
    if interval:
        first, y1, last, y2 = interval.groups()
        return _month_span(first, y1)[0], min(end, _month_span(last, y2)[1])
    m = re.search(
        rf"\b(?:in|during|for|throughout) ({MONTHS}) (20\d{{2}})\b",
        question,
        re.IGNORECASE,
    )
    if m:
        start, last = _month_span(*m.groups())
        return start, min(end, last)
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
        start, last = _month_span(*relative.groups())
        return start, min(end, last)
    start = end - timedelta(days=89)
    # A trading comparison can name the other side's period only. Keep recent
    # trades too. Never infer insider dates from a fiscal or earnings quarter.
    quarters = re.findall(
        r"(?<!fiscal )\bQ([1-4]) (20\d{2}) (?:institutional|insider|share|fund) "
        r"(?:inflows?|outflows?|flows?|purchases?|sales?|buys?|selling|buying|trades?|holdings?|divestments?)\b",
        question,
        re.IGNORECASE,
    )
    if len(quarters) == 1 and TOPIC.search(question):
        quarter, year = map(int, quarters[0])
        first = date(year, 3 * quarter - 2, 1)
        start = min(start, first)
    return start, end


PROPER_NAME = r"[A-Z][\w.&-]*(?:\s+(?:&\s+)?[A-Z][\w.&-]*){0,4}"
_SYMBOL = r"[A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)?"
_LISTING = re.compile(
    rf"\((?:(?P<exchange>NYSE|NASDAQ)\s*:\s*)?(?P<name>{_SYMBOL})\)|\$(?P<cash>{_SYMBOL})(?!\w)"
)
_NON_ISSUER = re.compile(
    r"^\s+(?:segments?|divisions?|(?:business )?units?|platforms?|brands?|product lines?)\b",
    re.IGNORECASE,
)
_OTHER_ROLE = re.compile(
    r"\b(?:(?:analysts?|brokers?|advisers?|advisors?) (?:at|of|for|by|from|in)|"
    r"(?:competitive threat posed|concentration of ownership|"
    r"(?:price )?target (?:cuts?|reductions?|revisions?)|upgrades?|downgrades?) (?:by|from))\s*$",
    re.IGNORECASE,
)


def named_issuers(question):
    """Literal possessives and share names. Do not expand an incomplete company name."""
    for match in re.finditer(
        rf"\b({PROPER_NAME})(?:[’']s\b|(?<=s)[’'](?=\s|$)|(?=\s+(?:common )?(?:stock|shares)\b))",
        question,
    ):
        if not _OTHER_ROLE.search(question[: match.start()]):
            yield re.sub(
                r"^(?:In|At|For|How|Was|Is|Did|Do|On|Will|Can|Could|Does|What|Given|"
                r"Following|Considering|Evaluating|Evaluate|Compare|With)\s+",
                "",
                match[1],
            )


def _directory_name(value):
    """Ignore Latin accents for SEC discovery only. Reject ambiguous directory hits."""
    # A standalone conjunction can alternate with an ampersand. Do not
    # rewrite an initialism such as AT&T or expand an abbreviated legal name.
    value = re.sub(r"(?<=\w)\s+and\s+(?=\w)", " & ", value, flags=re.IGNORECASE)
    if value.isascii():
        # Some directory entries put a pair of personal initials after
        # the surname. Keep all three words and reject duplicate CIKs as usual.
        return re.sub(r"^([a-z] [a-z]) ([a-z]{3,})$", r"\2 \1", company_name(value))
    text = "".join(
        c
        for c in unicodedata.normalize("NFD", value)
        if unicodedata.category(c) != "Mn"
    )
    # Never silently discard an untransliterated letter to create a different name.
    if any(c.isalnum() and not c.isascii() for c in text):
        return ""
    return company_name(text)


def issuers(registry, titles, question):
    # An acronym beside a business segment can also be an unrelated security.
    # The current registry is a directory only. The dated filing must match again.
    symbols, excluded = [], set()
    for listing in _LISTING.finditer(question):
        symbol = listing["name"] or listing["cash"]
        if not (listing["cash"] or listing["exchange"]) and _NON_ISSUER.match(
            question[listing.end() :]
        ):
            excluded.add(symbol)
        else:
            symbols.append(symbol)
    hints = list(dict.fromkeys([*symbols, *titles, *named_issuers(question)]))
    for match in re.finditer(
        r"\b(?:at|of|for|by|from|in) (" + PROPER_NAME + ")", question
    ):
        h = match[1]
        if not _OTHER_ROLE.search(question[: match.start(1)]) and h not in hints:
            hints.append(h)
    excluded.difference_update(symbols)
    wanted = {h: set() for h in hints if h and len(h) <= 100 and h not in excluded}
    names = {h: _directory_name(h) for h in wanted}
    for row in registry.values():
        cik, ticker, name = (
            str(row["cik_str"]),
            row["ticker"],
            _directory_name(row["title"]),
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


def _ordered_filings(http, cik, start, end, cutoff):
    prefix = f"CIK{int(cik):010d}"
    index = json.loads(http(SUBMISSIONS + prefix + ".json", max_bytes=12_000_000))
    if str(index.get("cik", "")).lstrip("0") != cik:
        return [], 0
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
    ordered = sorted(
        eligible, key=lambda f: (f.period, f.available, f.accession), reverse=True
    )
    if len(ordered) <= MAX_FILINGS or (end - start).days < 31:
        return ordered, 0
    # A board-wide award can consume most of a multi-month search in one
    # day. Give distinct report dates first access to the same filing budget.
    by_date = {}
    for item in ordered:
        if str(start) <= item.period:
            by_date.setdefault(item.period, item)
    return list(dict.fromkeys([*by_date.values(), *ordered])), len(by_date)


def filings(http, cik, start, end, cutoff):
    ordered, _ = _ordered_filings(http, cik, start, end, cutoff)
    return ordered[:MAX_FILINGS]


def number(node, path):
    value = node.findtext(path, "").strip()
    return value if re.fullmatch(r"(?:\d+(?:\.\d*)?|\.\d+)", value) else ""


def _document(raw):
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("Unexpected ownership XML declaration")
    return ET.fromstring(raw)


def transactions(raw, filing, cik, hints, start, end):
    return _transactions(
        _document(raw), filing, cik, hints, start, end, version=READER_VERSION
    )


def _transactions(root, filing, cik, hints, start, end, *, version):
    if type(version) is not int or version not in (1, 2):
        raise ValueError("Unknown transaction reader")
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
            if version >= 2 and table == "I" and ownership:
                after = number(
                    row, "postTransactionAmounts/sharesOwnedFollowingTransaction/value"
                )
                if after:
                    balance = format(Decimal(after), ",f")
                    if "." in balance:
                        balance = balance.rstrip("0").rstrip(".")
                    text += f" Reported balance after this transaction for this security ({ownership}): {balance} units."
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


def replay_transactions(raw, original, cik, start, end):
    """Recover filed rows independently of the stored text, title and locator."""
    root = _document(raw)
    period = root.findtext("periodOfReport", "")
    form = root.findtext("documentType", "")
    primary = original.get("primary", original["raw_url"].rsplit("/", 1)[-1])
    filing = Filing(
        original["accession"],
        form,
        original["filed"],
        original["available"],
        period,
        primary,
    )
    if (
        form not in {"4", "4/A"}
        or day(period) > min(end, day(filing.filed))
        or day(filing.filed) < start
        or not PRIMARY.fullmatch(primary)
        or filing.url(cik, raw=True) != original["raw_url"]
    ):
        raise ValueError("Inconsistent Form 4 identity or period")
    company = root.findtext("issuer/issuerName", "")
    return _transactions(
        root,
        filing,
        cik,
        [company],
        start,
        end,
        version=original.get("reader_version", 1),
    )


# These identifiers are document metadata. They are never numeric operands.
# The filing type comes from the title reconstructed by the XML reader.
SEC_NAMES = re.compile(
    r"\{\{[^{}\n]*\}\}|(?<![\w$%.\-])(?:Form 4(?:/A)?|Rule 10b5-1|Form 10-[QK])"
    r"(?![\w%/+\-]|[.,]\d|\s*(?:%|[£$€]|million\b|billion\b|shares?\b|units?\b|percent\b|bps\b))",
    re.IGNORECASE,
)
LABELS = {
    "Form 4": "◇FILING◇",
    "Form 4/A": "◇AMENDMENT◇",
    "Rule 10b5-1": "◇TRADINGRULE◇",
    "Form 10-Q": "◇QUARTERLYREPORT◇",
    "Form 10-K": "◇ANNUALREPORT◇",
}


def periodic_form(row, term, cutoff):
    """Require the same dated SEC document, accession, form and canonical URL."""
    if (
        row.get("kind") != "sec_filing"
        or not row.get("available")
        or day(row["available"]) > day(cutoff)
    ):
        return False
    issued = re.fullmatch(
        r".+ — SEC (10-[QK]), accession (\d{10}-\d\d-\d{6})", row.get("title", "")
    )
    url = row.get("edition", "")
    return bool(
        issued
        and term == "Form " + issued[1]
        and re.fullmatch(
            re.escape(ARCHIVES)
            + r"[1-9]\d*/"
            + issued[2].replace("-", "")
            + r"/[A-Za-z0-9._-]+\.html?",
            url,
        )
        and row.get("url", "").split("#:~:text=")[0] == url
        and row.get("locator")
    )


def bind_identifiers(text, witnesses, passages, cutoff):
    """Protect only fully spelled, directly cited filing labels during number validation."""
    labels = {}
    if not any(term in text for term in LABELS):
        return text, labels
    if "◇" in text:
        raise ValueError("Reserved document label in claim")

    def bind(match):
        term = match[0]
        if term not in LABELS:
            return term
        if term in {"Form 10-Q", "Form 10-K"}:
            filings = [
                passages[k]
                for k in witnesses
                if passages[k].get("kind") == "sec_filing"
            ]
            if not filings or not all(periodic_form(p, term, cutoff) for p in filings):
                return term
            token = LABELS[term]
            labels[token] = (term, labels.get(token, (term, 0))[1] + 1)
            return token
        for pid, quotes in witnesses.items():
            row = passages[pid]
            if (
                row.get("kind") != KIND
                or not row.get("url", "").startswith(ARCHIVES)
                or row["url"] != row.get("edition")
                or not row.get("available")
                or day(row["available"]) > day(cutoff)
                or not row.get("locator", "").startswith(
                    (
                        "Table I, non-derivative transaction ",
                        "Table II, derivative transaction ",
                    )
                )
            ):
                continue
            if term.startswith("Form"):
                found = f" — SEC {term} insider transactions, " in row.get("title", "")
            else:
                found = any(re.search(r"\bRule 10b5-1\b(?!-)", q) for q in quotes)
            if found:
                token = LABELS[term]
                labels[token] = (term, labels.get(token, (term, 0))[1] + 1)
                return token
        return term

    return SEC_NAMES.sub(bind, text), labels


def restore_identifiers(text, labels):
    """No placeholder can create an extra value through a citation or calculation."""
    for token, (term, count) in labels.items():
        if text.count(token) != count:
            raise ValueError("Ambiguous filing label")
        text = text.replace(token, term)
    return text


def check_actions(text, witnesses, passages, mode):
    """Check explicit trade attributions. Only a filed sale can support a positive sale claim."""
    if mode == "conditional" or not TRADE.search(text):
        return
    facts = {}
    for pid in witnesses:
        p = passages[pid]
        if p.get("kind") != KIND:
            continue
        trade = re.match(
            r"(.+?)\. \d{4}-\d\d-\d\d: ([\d,.]+) units of .+? "
            r"(?:disposed|acquired)\. Code ([A-Z]) \(",
            p["text"],
        )
        if trade:
            facts[pid] = trade.groups()
    if not facts:
        return
    for clause in re.split(
        r"(?<=[.!?;])\s+|\s+(?:but|while|whereas)\s+", text, flags=re.IGNORECASE
    ):
        last = 0
        for match in TRADE.finditer(clause):
            subject = clause[last : match.start()]
            last = match.end()
            if re.search(
                r"\b(?:not|never|no|without|neither|whether|if|unconfirmed|unverified)\b[^,;.!?]{0,42}$",
                subject,
                re.IGNORECASE,
            ):
                continue
            required = "S" if match["sale"] else "P"
            amount = re.match(
                r"\s+(?:of\s+)?\{\{(P\d+)\|([^{}]+)\}\}(\s+(?:shares?|units?)\b)?",
                clause[match.end() :],
                re.IGNORECASE,
            )
            if amount and amount[1] not in facts:
                continue
            if not amount and len(facts) != len(witnesses):
                continue
            relevant = [facts[amount[1]]] if amount else list(facts.values())
            owners = [
                owner
                for owner, units, code in relevant
                if code == required
                and (not amount or not amount[3] or units == amount[2])
            ]
            if not owners or any(
                role.search(subject) and not any(role.search(owner) for owner in owners)
                for role in ROLE_NAMES
            ):
                raise ValueError(
                    f"Cite a matching Form 4 code {required} for each stated trader and amount. "
                    "Separate awards, forfeitures and tax withholding from market transactions."
                )


def dated_trades(question):
    targets = set()
    for match in DATED_TRADE.finditer(question):
        try:
            stamp = datetime.strptime(
                f"{match[1] or match[4]} {match[2] or match[3]} {match[5]}", "%d %B %Y"
            ).date()
        except ValueError:
            continue
        targets.add(stamp.isoformat())
    return targets


def named_trades(rows, question):
    """Prefer the requested trade date and match only one named owner."""
    ignore = {
        "chief",
        "executive",
        "officer",
        "director",
        "stock",
        "common",
        "shares",
        "chair",
        "company",
        "founder",
        "group",
        "president",
        "sale",
        "purchase",
        "management",
        "reported",
        "insider",
        "financial",
        "member",
        "the",
        "and",
    }
    words = {
        s.lower() for s in re.findall(r"\b[A-Z][a-zA-Z-]{3,}\b", question)
    } - ignore
    owners = defaultdict(list)
    for row in rows:
        if row.kind != KIND or not row.text.startswith("Reporting owner: "):
            continue
        name = (
            row.text.removeprefix("Reporting owner: ")
            .split(" (", 1)[0]
            .split(". 20", 1)[0]
        )
        if words.intersection(re.findall(r"[a-z-]{4,}", name.lower())):
            owners[name].append(row)
    if DATED_TRADE.search(question):
        dates = dated_trades(question)
        if len(dates) != 1:
            return []
        # SEC ownership records usually place the family name first. A shared
        # surname alone cannot distinguish a director from a named officer.
        exact = []
        for name, items in owners.items():
            parts = re.findall(r"[A-Za-z]+(?:-[A-Za-z]+)*", name)
            if len(parts) < 2 or min(map(len, parts[:2])) < 2:
                continue
            if any(
                re.search(
                    r"\b" + re.escape(x + " " + y) + r"\b", question, re.IGNORECASE
                )
                for x, y in (parts[:2], parts[:2][::-1])
            ):
                exact.append(items)
        if len(exact) != 1:
            return []
        key = next(iter(dates))
        dated = [p for p in exact[0] if ". " + key + ":" in p.text]
        if len({p.edition for p in dated}) != 1:
            return []
        return dated
    if len(owners) != 1:
        return []
    matches = next(iter(owners.values()))
    latest = max(p.available for p in matches)
    if len({p.edition for p in matches if p.available == latest}) != 1:
        return []
    return [p for p in matches if p.available == latest]


def supplement_order(rows, question):
    """Retain the named officers' actions and contrary dispositions before repeat awards."""
    roles = [pattern for pattern in ROLE_NAMES if pattern.search(question)]
    if not roles:
        return rows
    selling = re.search(
        r"\b(?:sold|sales?|selling|sells?|disposals?)\b", question, re.IGNORECASE
    )
    buying = re.search(
        r"\b(?:bought|purchases?|buying|buys?)\b", question, re.IGNORECASE
    )

    def priority(p):
        role = any(r.search(p.title) for r in roles)
        if not role:
            return 3
        code = re.search(r"\. Code ([A-Z]) \(", p.text)
        action = code[1] if code else None
        if (selling and action == "S") or (buying and action == "P"):
            return 0
        if selling and action in {"D", "F", "G"}:
            return 1
        return 2

    return sorted(rows, key=priority)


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
    ordered, dates = (
        _ordered_filings(http, cik, start, end, cutoff) if start <= end else ([], 0)
    )
    # Give explicitly dated transactions priority within the existing filing
    # cap. The date is a lookup key only. Every source must still match the
    # issuer, filing window, publication cutoff and original transaction XML.
    targets = {k for k in dated_trades(question) if str(start) <= k <= str(end)}
    if targets:
        ordered.sort(key=lambda item: item.period not in targets)
        dates = 0  # The original first-per-date boundary no longer applies.
    director_awards = set()
    count = min(MAX_FILINGS, len(ordered))
    for i in range(count):
        if i == dates and director_awards:
            # A board award is a weak lead for an executive transaction.
            # Keep that first sample and defer repeats within the same cap.
            ordered[i:] = sorted(ordered[i:], key=lambda f: f.period in director_awards)
        filing = ordered[i]
        url = filing.url(cik, raw=True)
        try:
            raw = xml(url, max_bytes=2_000_000)
            root = _document(raw)
            found = _transactions(
                root, filing, cik, hints, start, end, version=READER_VERSION
            )
            if found:
                if (
                    i < dates
                    and OFFICERS.search(question)
                    and all(r[2] == "A" for r in found)
                    and all(
                        owner.findtext(
                            "reportingOwnerRelationship/isDirector", ""
                        ).lower()
                        in {"1", "true"}
                        and owner.findtext(
                            "reportingOwnerRelationship/isOfficer", ""
                        ).lower()
                        not in {"1", "true"}
                        for owner in root.findall("reportingOwner")
                    )
                ):
                    director_awards.add(filing.period)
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
                        "reader_version": READER_VERSION,
                        "accession": filing.accession,
                        "filed": filing.filed,
                        "available": filing.available,
                        "primary": filing.primary,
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
        "filings_examined": count,
        "originals": receipts,
        "failures": failures,
    }
