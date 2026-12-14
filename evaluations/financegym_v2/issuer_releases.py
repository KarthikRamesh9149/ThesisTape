"""Quarterly issuer releases admitted by their original dateline, period and edition."""

import calendar
import json
import re
from datetime import date, datetime, timedelta
from html import unescape
from io import BytesIO
from urllib.parse import unquote, urlencode, urlsplit

from pypdf import PdfReader

from .evidence import day

AMAZON = "s2.q4cdn.com"
EXCHANGE = "live.euronext.com"
ROOT = "/sites/default/files/company_press_releases/attachments/"
ORDINALS = ("first", "second", "third", "fourth")
PUBLISHERS = {"Amazon": r"\b(?:amazon(?:\.com)?|amzn)\b", "ASML": r"\basml\b"}
METRICS = re.compile(
    r"\brevenue|net sales|income|net bookings|earnings|margin|financial results|cash flow|profit",
    re.IGNORECASE,
)
QUARTER = re.compile(
    r"\b(?:Q([1-4])|("
    + "|".join(ORDINALS)
    + r")[ -](?:fiscal[ -])?quarter)\s+(?:of\s+)?(?:(?:fiscal(?: year)?\s+)|FY\s*)?(20\d\d)\b",
    re.IGNORECASE,
)
EDITION = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),\s*(20\d\d)\b",
    re.IGNORECASE,
)


def issuer(text):
    if METRICS.search(text):
        return next(
            (
                name
                for name, pattern in PUBLISHERS.items()
                if re.search(pattern, text, re.IGNORECASE)
            ),
            None,
        )
    return None


MONTHS = "|".join(calendar.month_name[1:])
ENDING = re.compile(
    rf"\bquarter (?:ended|ending)\s+(?:on\s+)?(?:(20\d\d-\d{{2}}-\d{{2}})|"
    rf"({MONTHS})(?:\s+(\d{{1,2}}),?)?\s+(20\d\d)|(\d{{1,2}})\s+({MONTHS})\s+(20\d\d))\b",
    re.IGNORECASE,
)


def specified_ending(text):
    m = ENDING.search(text)
    if not m:
        return None
    if m[1]:
        return date.fromisoformat(m[1]).isoformat()
    year = int(m[4] or m[7])
    month = datetime.strptime((m[2] or m[6]).title(), "%B").month
    day_of_month = m[3] or m[5]
    return (
        date(year, month, int(day_of_month)).isoformat()
        if day_of_month
        else f"{year:04d}-{month:02d}"
    )


def quarter(text):
    m = QUARTER.search(text)
    if m:
        return int(m[3]), int(m[1]) if m[1] else ORDINALS.index(m[2].lower()) + 1
    m = re.search(
        r"\b(?:FY\s*|fiscal (?:year )?)(20\d\d)[ ,/-]+(?:Q([1-4])|(first|second|third|fourth)[ -]quarter)\b",
        text,
        re.IGNORECASE,
    )
    if m:
        return int(m[1]), int(m[2]) if m[2] else ORDINALS.index(m[3].lower()) + 1
    end = specified_ending(text)
    if end:
        return int(end[:4]), (int(end[5:7]) - 1) // 3 + 1
    return None


def quarter_end(y, q):
    return date(y, q * 3, calendar.monthrange(y, q * 3)[1])


def amazon_leads(y, q):
    base = f"https://{AMAZON}/299287126/files/doc_financials/{y}/q{q}/"
    return [
        base + v
        for v in (
            f"AMZN-Q{q}-{y}-Earnings-Release.pdf",
            f"Amazon-Q{q}-{y}-Earnings-Release.pdf",
            f"AMZN-Q{q}-{y}-Earnings-Release-Final.pdf",
        )
    ]


def exchange_leads(http, year, q, start, end):
    """Follow the same dated search form, article and attachment as an Amsterdam archive reader."""
    params = urlencode(
        {
            "combine": "ASML",
            "field_company_pr_pub_datetime_start": f"{start} 00:00:00",
            "field_company_pr_pub_datetime_end": f"{end} 23:59:59",
        }
    )
    archive = f"https://{EXCHANGE}/en/listview/company-press-releases-by-mkt-arch/404/all?{params}"
    listing = http(archive, max_bytes=1_500_000).decode("utf-8")
    for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", listing, re.IGNORECASE | re.DOTALL):
        link = re.search(
            r'data-node-nid="(\d{1,12})"[^>]*>([^<]*)</a>', tr, re.IGNORECASE
        )
        stamp = re.search(r">(\s*\d{1,2} [A-Z][a-z]{2} 20\d\d)\s*<", tr)
        if (
            not link
            or not stamp
            or not re.search(
                rf"\bASML\b.*\bQ{q} {year}\b",
                " ".join(unescape(link[2]).split()),
                re.IGNORECASE,
            )
        ):
            continue
        released = datetime.strptime(stamp[1].strip(), "%d %b %Y").date()
        if not start <= released <= end:
            continue
        article = http(
            f"https://{EXCHANGE}/en/ajax/node/company-press-release/{link[1]}",
            max_bytes=1_000_000,
        ).decode("utf-8")
        for path in re.findall(r'href="([^"]+\.pdf)"', article, re.IGNORECASE):
            url = f"https://{EXCHANGE}" + unescape(path)
            if pdf_route(url, str(end)) == ("ASML", year, q, released):
                yield url


def leads(name, period, cutoff, http):
    if not period:
        return []
    year, q = period
    close = quarter_end(year, q)
    if close >= cutoff:
        return []
    if name == "Amazon":
        return amazon_leads(year, q)
    if name == "ASML":
        return exchange_leads(
            http,
            year,
            q,
            close + timedelta(days=1),
            min(cutoff, close + timedelta(days=100)),
        )
    return []


def pdf_route(url, cutoff):
    u = urlsplit(url)
    if u.scheme != "https" or u.netloc != u.hostname or u.fragment or u.query:
        return None
    if u.netloc == AMAZON:
        m = re.fullmatch(
            r"/299287126/files/doc_financials/(20\d\d)/q([1-4])/(?:AMZN|Amazon)-Q\2-\1-Earnings-Release(?:-Final)?\.pdf",
            u.path,
            re.IGNORECASE,
        )
        if m and quarter_end(int(m[1]), int(m[2])) < day(cutoff):
            return "Amazon", int(m[1]), int(m[2]), None
    if u.netloc == EXCHANGE:
        m = re.fullmatch(
            re.escape(ROOT)
            + r"(20\d\d/\d\d/\d\d)/cpr01_(?:notified|hugin)_(?:20\d\d_\d\d_\d\d )?(?:ASML )?Press Release (?:ASML )?Quarterly Results Q([1-4]) (20\d\d)\.pdf",
            unquote(u.path),
            re.IGNORECASE,
        )
        if m:
            try:
                published = day(m[1].replace("/", "-"))
            except ValueError:
                return None
            if quarter_end(int(m[3]), int(m[2])) < published <= day(cutoff):
                return "ASML", int(m[3]), int(m[2]), published
    return None


def edition(url, cutoff, raw):
    route = pdf_route(url, cutoff)
    if not route or not raw or not raw.startswith(b"%PDF-"):
        return None
    company, y, q, exchange_day = route
    page = " ".join((PdfReader(BytesIO(raw)).pages[0].extract_text() or "").split())[
        :1600
    ]
    location = "SEATTLE" if company == "Amazon" else "VELDHOVEN"
    entry = re.search(
        r"\b" + location + r"\b.{0,75}?" + EDITION.pattern, page, re.IGNORECASE
    )
    if not entry:
        return None
    released = datetime.strptime(f"{entry[1]} {entry[2]} {entry[3]}", "%B %d %Y").date()
    if (
        not (
            quarter_end(y, q)
            < released
            <= min(day(cutoff), quarter_end(y, q) + timedelta(days=100))
        )
        or exchange_day
        and exchange_day != released
    ):
        return None
    period = re.search(
        rf"\b(?:Q{q}(?: of)? {y}|{y} {ORDINALS[q - 1]}[ -]{{1,2}}quarter|{ORDINALS[q - 1]}[ -]quarter (?:ended|of) .{{0,22}}?{y})\b",
        page,
        re.IGNORECASE,
    )
    identity = re.search(
        r"\bAmazon\.com,? Inc\.|\bASML Holding N\.?V\.?", page, re.IGNORECASE
    )
    if not period or not identity or company.casefold() not in identity[0].casefold():
        return None
    return {
        "id": f"{company}-{y}q{q}",
        "date": str(released),
        "available": str(released),
        "title": f"{company} Q{q} {y} earnings release",
        "publisher": company,
        "zone": "America/Los_Angeles" if company == "Amazon" else "Europe/Amsterdam",
        "url": url,
    }


def company_name(name):
    # EDGAR sometimes appends a legal domicile or /NEW to the registry name.
    name = re.sub(r"\s*/(?:new|[a-z]{2})/?\s*$", "", name, flags=re.IGNORECASE)
    name = re.sub(r"\s*\([^)]*\)", "", name).casefold()
    return " ".join(
        w
        for w in re.findall(r"[a-z0-9]+", name)
        if w
        not in {
            "inc",
            "incorporated",
            "corporation",
            "corp",
            "co",
            "company",
            "plc",
            "holdings",
            "holding",
            "the",
            "ltd",
            "limited",
        }
    )


def fiscal_period(http, cik, period, text):
    """Map a fiscal quarter label to calendar months using the issuer's year-end."""
    if re.search(
        r"quarter ended|calendar (?:year|quarter)|calendar Q", text, re.IGNORECASE
    ):
        return period
    row = json.loads(
        http(
            f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json",
            max_bytes=12_000_000,
        )
    )
    year, quarter_number = period
    ending = row.get("fiscalYearEnd", "")
    if int(row.get("cik", 0)) != int(cik) or not re.fullmatch(
        r"(?:03|06|09|12)(?:28|29|30|31)", ending
    ):
        return None
    month = int(ending[:2]) - (4 - quarter_number) * 3
    return (year if month > 0 else year - 1, ((month - 1) % 12) // 3 + 1)


def frame_issuer(http, period, titles, cutoff):
    """Use the frame solely as a name-to-CIK directory. Its present-day values never become evidence."""
    y, q = period
    if not titles:
        return None
    if quarter_end(y, q) >= cutoff:
        # This lookup supplies identity only. A fiscal quarter can finish before
        # the identically numbered calendar quarter.
        q = (cutoff.month - 1) // 3
        if q == 0:
            y, q = cutoff.year - 1, 4
        else:
            y = cutoff.year
    url = f"https://data.sec.gov/api/xbrl/frames/us-gaap/OperatingIncomeLoss/USD/CY{y}Q{q}.json"
    frame = json.loads(http(url, max_bytes=8_000_000))
    if frame.get("tag") != "OperatingIncomeLoss" or frame.get("ccp") != f"CY{y}Q{q}":
        raise ValueError("Unexpected SEC frame")
    requested = {company_name(t): t for t in titles if company_name(t)}
    # The planner often names an earnings call or filing rather than giving the legal
    # name alone. Resolve only the complete issuer prefix before a document marker.
    for title in titles:
        parts = re.split(
            r"\s+(?:[-–—]\s*)?(?=(?:reports?|announces?|posts?|Q[1-4]|FY\s*20\d{2}|fiscal|first[ -]quarter|second[ -]quarter|third[ -]quarter|fourth[ -]quarter|quarterly|earnings|annual report|financial results|form (?:8-K|10-[QK]))\b)",
            title,
            maxsplit=1,
            flags=re.IGNORECASE,
        )
        if len(parts) == 2 and (prefix := company_name(parts[0])):
            requested.setdefault(prefix, parts[0].strip(" ,-–—"))
    matches = {
        (str(r["cik"]), requested[name])
        for r in frame["data"]
        if (name := company_name(r["entityName"])) in requested
        and re.fullmatch(r"[1-9]\d{0,9}", str(r["cik"]))
    }
    return next(iter(matches)) if len(matches) == 1 else None
