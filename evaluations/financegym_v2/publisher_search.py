"""Publisher discovery leads. Every search is bounded by the task date; evidence comes from the verified PDF."""

import json
import re
from calendar import month_name, monthrange
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import lru_cache
from urllib.parse import urlencode, urlsplit
from zoneinfo import ZoneInfo

from . import labour_tables

BANK = "www.bankofengland.co.uk"
BANK_PATH = "/-/media/boe/files/monetary-policy-summary-and-minutes/"
LABOUR = "www.bls.gov"
JOBS_PATH = "/news.release/archives/empsit_"
CPI_PATH = "/news.release/archives/cpi_"
PPI_PATH = "/news.release/archives/ppi_"
US = r"\b(?:(?-i:US)\b|U\.S\.|United States\b|BLS\b|Bureau of Labor Statistics\b)"
PRODUCER = r"\b(?:PPI|producer[ -]prices?|producer inflation)\b"
PPI_QUERY = re.compile(
    rf"{US}.{{0,100}}{PRODUCER}|{PRODUCER}.{{0,100}}{US}", re.IGNORECASE
)
PRICES = r"\b(?:(?<!-)CPI\b(?!-W)|consumer price(?:s| index| inflation)?\b)"
CPI_QUERY = re.compile(
    rf"(?<!-)\bCPI-U\b|{US}.{{0,70}}{PRICES}|{PRICES}.{{0,70}}{US}", re.IGNORECASE
)
CENSUS = "www.census.gov"
CONSTRUCTION = "/construction/nrc/pdf/"
ISSUE = "newresconst_"
FED = "www.federalreserve.gov"
SEP_PATH = "/monetarypolicy/files/fomcprojtabl"
FED_ACTOR = r"\b(?:federal reserve|fomc|federal open market|federal funds|fed)\b"
PROJECTIONS = re.compile(
    r"\b(?:projections?|projected|dot[ -]plots?|median (?:rate|path)|(?-i:SEP))\b",
    re.IGNORECASE,
)


def wants_projections(question):
    return bool(
        re.search(r"\bsummary of economic projections\b", question, re.IGNORECASE)
        or re.search(FED_ACTOR, question, re.IGNORECASE)
        and PROJECTIONS.search(question)
    )


def _meeting_month(question):
    """Use the most recent named historical vintage, separate from forecast years."""
    months = []
    for name, year in re.findall(
        r"\b(March|June|September|December)(?: \d{1,2},?)? (20\d\d)\b",
        question.partition("?")[0],
        re.IGNORECASE,
    ):
        months.append(datetime.strptime(f"{name} {year}", "%B %Y").date())
    return max(months, default=None)


def _comparison_years(question):
    """Only enforce years explicitly requested for a comparison in the historical clause."""
    history = question.partition("?")[0]
    if not re.search(
        r"\b(?:compar\w*|previous|earlier|prior|versus|vs|revis\w*|change\w*|from)\b",
        history,
        re.IGNORECASE,
    ):
        return set()
    without_vintages = re.sub(
        r"\b(?:March|June|September|December)(?: \d{1,2},?)? 20\d\d\b",
        "",
        history,
        flags=re.IGNORECASE,
    )
    return {int(y) for y in re.findall(r"\b20\d\d\b", without_vintages)}


ROUTES = (
    (
        r"\bberkshire(?: hathaway)?\b|\bbrk[. -][ab]\b",
        "www.berkshirehathaway.com",
        "/news/",
    ),
    (r"\bnintendo\b", "www.nintendo.co.jp", "/ir/pdf/"),
    (
        r"\bfederal reserve\b|\bfomc\b|\bfederal open market\b",
        FED,
        "/monetarypolicy/files/",
    ),
    (
        r"\bstat(?:istics|s) canada\b|\bcanad(?:a|ian)\b.*\b(?:retail|gdp|employment|inflation)\b",
        "www150.statcan.gc.ca",
        "/n1/daily-quotidien/",
    ),
    (
        r"\b(?:bureau of economic analysis|BEA)\b|\b(?:US|U\.S\.|United States|American)\s+(?:real\s+)?(?:GDP|gross domestic product)\b",
        "www.bea.gov",
        "/sites/default/files/",
    ),
    (r"\bbank of england\b|\bUK\b.{0,38}\b(?:bank rate|MPC)\b", BANK, BANK_PATH),
    (labour_tables.TOPIC, LABOUR, labour_tables.PATH),
    (PPI_QUERY.pattern, LABOUR, PPI_PATH),
    (CPI_QUERY.pattern, LABOUR, CPI_PATH),
    (
        r"\bnonfarm payrolls?\b|\bbureau of labor statistics\b(?!.*\b(?:CPI|consumer price))|\b(?:US|U\.S\.|United States|American)\b.{0,52}\b(?:employment report|payrolls?|jobs report)\b",
        LABOUR,
        JOBS_PATH,
    ),
    (
        (
            r"\b(?:US\b|U\.S\.|United States\b|Census Bureau\b|HUD\b).{0,90}\b(?:housing starts|residential construction|building permits)\b"
            r"|\b(?:housing starts|residential construction|building permits)\b.{0,90}\b(?:US\b|U\.S\.|United States\b|Census Bureau\b|HUD\b)"
        ),
        CENSUS,
        CONSTRUCTION,
    ),
)
EARNINGS = re.compile(
    r"quarter|earnings|profit|sales|underwriting|financial results|fiscal year|full.year|guidance",
    re.IGNORECASE,
)


def routes(query):
    selected = [
        (host, path)
        for pattern, host, path in ROUTES
        if re.search(pattern, query, re.IGNORECASE)
    ]
    if wants_projections(query) and not any(h == FED for h, _ in selected):
        selected.append((FED, "/monetarypolicy/files/"))
    return selected


def archived_links(http, host, path, end):
    """Search dated captures, retaining only links with an independently checkable publisher date."""
    params = {
        "url": host + path,
        "matchType": "prefix",
        "from": (end - timedelta(days=120)).strftime("%Y%m%d"),
        "to": end.strftime("%Y%m%d") + "235959",
        "fl": "timestamp,original",
        "filter": "statuscode:200",
        "collapse": "urlkey",
        "limit": "160",
        "output": "json",
    }
    raw = http(
        "https://web.archive.org/cdx/search/cdx?" + urlencode(params), max_bytes=120000
    )
    data = json.loads(raw)
    if not isinstance(data, list) or not data or data[0] != ["timestamp", "original"]:
        return []
    latest = end.strftime("%Y%m%d") + "235959"
    urls = []
    for item in data[1:]:
        if not isinstance(item, list) or len(item) != 2:
            continue
        stamp, url = item
        if (
            not isinstance(stamp, str)
            or not re.fullmatch(r"\d{14}", stamp)
            or stamp > latest
            or not isinstance(url, str)
        ):
            continue
        parts = urlsplit(url)
        if (
            parts.netloc == host
            and parts.path.startswith(path)
            and parts.scheme in {"http", "https"}
            and not parts.query
            and not parts.fragment
        ):
            urls.append("https://" + host + parts.path)
    return list(dict.fromkeys(urls))


def calendar_dates(text, end):
    # An explicitly named decision day may be months before the cutoff. Never probe a future edition.
    parsed = []
    for value in re.findall(
        r"\b(?:[A-Z][a-z]{2,8} \d{1,2},? 20\d{2}|20\d{2}-\d{2}-\d{2})\b",
        text,
        re.IGNORECASE,
    ):
        for fmt in ("%B %d %Y", "%b %d %Y", "%Y-%m-%d"):
            try:
                d = datetime.strptime(value.replace(",", ""), fmt).date()
            except ValueError:
                continue
            if d <= end:
                parsed.append(d)
            break
    return parsed


def construction_months(text, end):
    """A filename identifies the observation month, never the publication date."""
    current = end.replace(day=1)
    named = []
    for value in re.findall(r"\b[A-Za-z]{3,9} 20\d\d\b", text):
        try:
            month = datetime.strptime(value, "%B %Y").date()
        except ValueError:
            continue
        if month < current:
            named.append(month)
    if named:
        return list(dict.fromkeys(named))[:2]
    previous = (current - timedelta(days=1)).replace(day=1)
    return [previous, (previous - timedelta(days=1)).replace(day=1)]


def _cpi_months(text, end):
    """Use observation months, ignoring a forecast after the historical question."""
    history = text.partition("?")[0]
    named = []
    for value in re.findall(r"\b[A-Za-z]{3,9} 20\d\d\b", history):
        try:
            named.append(datetime.strptime(value, "%B %Y").date())
        except ValueError:
            continue
    if named:
        return sorted({m for m in named if m < end.replace(day=1)}, reverse=True)[:2]
    return construction_months("", end)


_MONTH = r"(?:" + "|".join(month_name[1:]) + r")"
_NSA_CHANGE = (
    r"(?:(?:increased|decreased|rose|fell|declined) \d+\.\d percent|was unchanged)"
)
_NSA_PARAGRAPH = re.compile(
    r"\bN ?ot seasonally adjusted CPI measures T ?he Consumer Price Index for "
    r"All Urban Consumers \(CPI-U\) "
    + _NSA_CHANGE
    + r" over the last 12 months to an index level of \d+\.\d{3} \(1982-84=100\)\. "
    r"For the month, the index " + _NSA_CHANGE + r" prior to seasonal adjustment\."
)


def cpi_rollover(question, cutoff):
    """Identify the departing month in an explicit US all-items annual comparison."""
    split = re.search(
        r"\b(?:will|do you expect|would|is)\b[^?.!]+\?\s*$", question, re.IGNORECASE
    )
    if not split:
        return None
    history, forecast = question[: split.start()], split[0]
    if (
        not CPI_QUERY.search(history)
        or not re.search(US, history, re.IGNORECASE)
        or not re.search(
            r"\b(?:12[ -]month|year[ -]over[ -]year|annual|yoy)\b",
            forecast,
            re.IGNORECASE,
        )
        or not re.search(
            r"\b(?:unadjusted|not seasonally adjusted)\b", forecast, re.IGNORECASE
        )
        or not re.search(r"\ball[ -]items CPI-U\b", forecast, re.IGNORECASE)
        or re.search(
            r"\b(?:core|excluding|less food|CPI-W|C-CPI-U|chained)\b",
            forecast,
            re.IGNORECASE,
        )
    ):
        return None
    past = re.findall(rf"\b({_MONTH}) (20\d\d)\b", history, re.IGNORECASE)
    match = re.search(
        rf"\b(?:higher|lower|greater|smaller|faster|slower) in ({_MONTH})(?: (20\d\d))? "
        rf"than (?:in )?({_MONTH})(?: (20\d\d))?\?\s*$",
        forecast,
        re.IGNORECASE,
    )
    if len(past) != 1 or not match:
        return None
    current = datetime.strptime(" ".join(past[0]), "%B %Y").date()
    target = current.replace(
        day=monthrange(current.year, current.month)[1]
    ) + timedelta(days=1)
    if (
        target != datetime.fromisoformat(cutoff).date().replace(day=1)
        or match[1].casefold() != target.strftime("%B").casefold()
        or match[3].casefold() != current.strftime("%B").casefold()
        or (match[2] and int(match[2]) != target.year)
        or (match[4] and int(match[4]) != current.year)
    ):
        return None
    return {
        "current_month": current.strftime("%B %Y"),
        "forecast_month": target.strftime("%B %Y"),
        "comparison_month": target.replace(year=target.year - 1).strftime("%B %Y"),
    }


def cpi_role(url, cutoff, periods):
    """Classify discovery URLs only. Admission still requires the publisher PDF."""
    if periods and url.startswith(f"https://{LABOUR}{CPI_PATH}"):
        release = macro_lead(url, cutoff)
        if release:
            month = (release.replace(day=1) - timedelta(days=1)).strftime("%B %Y")
            for role in ("current", "comparison"):
                if periods[role + "_month"] == month:
                    return role
    return None


def _nsa_role(row, cutoff, periods):
    url = row.get("edition", "")
    role = cpi_role(url, cutoff, periods)
    if role:
        published = macro_lead(url, cutoff).isoformat()
        if (
            row.get("kind") == "publisher_pdf"
            and row.get("publisher") == "Bureau of Labor Statistics"
            and row.get("available") == published
            and row.get("title")
            == (
                "Bureau of Labor Statistics Consumer Price Index, "
                f"{periods[role + '_month']}, released {published}"
            )
            and row.get("locator") == "p. 4"
            and row.get("url") == url + "#page=4"
        ):
            return role
    return None


def cpi_rollover_evidence(question, cutoff, evidence):
    """Resolve only complete, unambiguous, exact paragraph IDs after reranking."""
    periods = cpi_rollover(question, cutoff)
    if not periods:
        return {}
    result = {}
    for pid, passage in evidence.items():
        row = passage if isinstance(passage, dict) else passage.public()
        role = _nsa_role(row, cutoff, periods)
        if role and _NSA_PARAGRAPH.fullmatch(row.get("text", "")):
            if not isinstance(passage, dict) and (
                not passage.page_views
                or _NSA_PARAGRAPH.findall(passage.page_views[0]) != [passage.text]
            ):
                return {}
            if role in result:
                return {}
            result[role] = pid
    return result if len(result) == 2 else {}


def _unadjusted_paragraphs(passages, cutoff, periods):
    """Extract complete, population-specific text from a single verified page."""
    selected = {}
    for p in passages:
        if p.locator != "p. 4" or not p.page_views:
            continue
        role = _nsa_role(p.public(), cutoff, periods)
        if not role or not any(p.text in view for view in p.page_views):
            continue
        hits = _NSA_PARAGRAPH.findall(p.page_views[0])
        if len(hits) != 1:
            return {}
        row = replace(p, text=hits[0])
        if role in selected and selected[role] != row:
            return {}
        selected[role] = row
    return selected


def cpi_release_passages(passages, cutoff, periods):
    """The companion contributes just its unadjusted CPI-U reading, never other series."""
    pair = _unadjusted_paragraphs(passages, cutoff, periods)
    if "comparison" in pair:
        return (pair["comparison"],)
    # Keep the latest narrative and component context. Isolate CPI-U before
    # the neighbouring CPI-W and chained CPI-U paragraphs can be merged.
    current = [
        p
        for p in passages
        if p.locator in {"p. 1", "p. 2", "p. 3"}
        and cpi_role(p.edition, cutoff, periods) == "current"
    ]
    if "current" in pair:
        current.append(pair["current"])
    return tuple(current)


def _cpi_urls(query, end):
    """Bounded discovery only. The printed header must confirm both dates."""
    days = []
    explicit = calendar_dates(query, end)
    periods = cpi_rollover(query, end.isoformat())
    if periods:
        # Interleave the two publication windows within the existing six probes.
        leads = [
            _cpi_urls("US CPI " + periods[k], end)
            for k in ("current_month", "comparison_month")
        ]
        return [u for pair in zip(*leads) for u in pair][:6]
    for ref in _cpi_months(query, end):
        first = ref.replace(day=monthrange(ref.year, ref.month)[1]) + timedelta(days=1)
        days.extend(d for d in explicit if d.replace(day=1) == first)
        for day in (12, 13, 14, 10, 11, 15, 16, 9, 8, 17):
            candidate = first.replace(day=day)
            if candidate <= end and candidate.weekday() < 5:
                days.append(candidate)
    return [
        f"https://{LABOUR}{CPI_PATH}{d:%m%d%Y}.pdf"
        for d in list(dict.fromkeys(days))[:6]
    ]


def ppi_period(question, cutoff):
    """A single named US producer-price observation, distinct from the outlook."""
    history = question.partition("?")[0]
    if not PPI_QUERY.search(history) or CPI_QUERY.search(history):
        return None
    named = {
        datetime.strptime(s, "%B %Y").date()
        for s in re.findall(rf"\b{_MONTH} 20\d\d\b", history, re.IGNORECASE)
    }
    if len(named) == 1:
        month = named.pop()
        if month < datetime.fromisoformat(cutoff).date().replace(day=1):
            return month
    return None


def ppi_lead(url, cutoff):
    match = re.fullmatch(
        re.escape(f"https://{LABOUR}{PPI_PATH}") + r"(\d{8})\.pdf", url
    )
    if match:
        try:
            release = datetime.strptime(match[1], "%m%d%Y").date()
        except ValueError:
            return None
        if release.isoformat() <= cutoff:
            return release
    return None


def ppi_headline(header, pub):
    month = pub.replace(day=1) - timedelta(days=1)
    folded = "".join(header[:900].split())
    return re.match(
        r"TransmissionofmaterialinthisreleaseisembargoeduntilUSDL\d{2}-\d{4}"
        rf"8:30a\.m\.\(ET\){pub:%A},{pub:%B}{pub.day},{pub:%Y}"
        r"Technicalinformation:.{1,180}?www\.bls\.gov/ppi.{1,100}?"
        rf"PRODUCERPRICEINDEXES[–—-]{month:%B%Y}"
        r"TheProducerPriceIndexforfinaldemand"
        r"(?:(?:rose|increased|advanced|movedup|fell|decreased|declined|edgedup|edgeddown)"
        r"\d+\.\dpercent|wasunchanged)"
        rf"in{month:%B},seasonallyadjusted,theU\.S\.BureauofLaborStatisticsreport(ed|s)",
        folded,
        re.IGNORECASE,
    )


def ppi_passages(passages, question, cutoff):
    """Keep literal page-local narratives and the complete header for Table 1 cells."""
    month = ppi_period(question, cutoff)
    if not month:
        return ()
    pages = {}
    for p in passages:
        release = ppi_lead(p.edition, cutoff)
        if (
            release
            and release.isoformat() == p.available
            and (release.replace(day=1) - timedelta(days=1)).replace(day=1) == month
            and p.kind == "publisher_pdf"
            and p.publisher == "Bureau of Labor Statistics"
            and p.url == p.edition + "#page=" + p.locator.removeprefix("p. ")
            and p.page_views
            and any(p.text in v for v in p.page_views)
        ):
            pages.setdefault(p.locator, p)
    cover = pages.get("p. 1")
    if not cover or not ppi_headline(
        cover.page_views[0], ppi_lead(cover.edition, cutoff)
    ):
        return ()
    summary = cover.page_views[0].partition("Chart 1.")[0].strip()
    if len(summary) > 1700:
        return ()
    result = [replace(cover, text=summary)]
    sectors = pages.get("p. 2")
    details = []
    if sectors and sectors.edition == cover.edition:
        body = sectors.page_views[0]
        parts = re.split(r"(?=Final demand (?:services|goods): )", body)
        if len(parts) == 3:
            for part in parts[1:]:
                section, sep, detail = part.partition("Product detail: ")
                if len(section) <= 800 and re.search(
                    rf"\bin {month:%B}\b", section[:190]
                ):
                    result.append(replace(sectors, text=section.strip()))
                    if sep and len(detail) <= 750:
                        details.append(replace(sectors, text=sep + detail.strip()))
    for page in pages.values():
        text = page.page_views[0]
        if page.edition != cover.edition or not text.startswith(
            "Table 1. Producer price index percentage changes and weights for Final Demand-Intermediate Demand groupings, seasonally adjusted "
            + f"[{month:%B %Y}]"
        ):
            continue
        header, _, body = text.partition(" Final Demand Final demand.")
        prior = month - timedelta(days=1)
        if (
            len(header) > 530
            or "Unadjusted 12-month percent change" not in header
            or "Seasonally adjusted 1-month percent change" not in header
            or not re.search(
                rf"\b{month:%b}\.? {month.year - 1} to {month:%b}\.? {month.year}p\b",
                header,
            )
            or not re.search(rf"\b{prior:%b}\.? to {month:%b}\.?p$", header)
        ):
            continue
        cells = r"(?:\. ){{4,}}FD {} \d+\.\d{{3}}(?: -?\d+\.\d){{6}}(?![\d.]| -?\d)"
        first = re.match(
            r"(?: \.){3,} FD 4 100\.000(?: -?\d+\.\d){6} Final demand goods"
            + cells.format("41"),
            body,
        )
        services = re.findall(r"Final demand services" + cells.format("42"), body)
        if first and len(services) == 1:
            result.extend(
                [
                    replace(page, text=text[: len(text) - len(body) + first.end()]),
                    replace(page, text=services[0]),
                ]
            )
        break
    return tuple(result + details)


def calendar_urls(host, query, end):
    """Bounded searches of public release series, including when search indexes return no links."""
    if host == CENSUS:
        return [
            f"https://{CENSUS}{CONSTRUCTION}{ISSUE}{month:%Y%m}.pdf"
            for month in construction_months(query, end)
        ]
    if host == BANK:
        first = end.replace(day=1)
        return [
            f"https://{BANK}{BANK_PATH}{month:%Y}/monetary-policy-summary-and-minutes-{month.strftime('%B').lower()}-{month:%Y}.pdf"
            for month in [first, (first - timedelta(days=1)).replace(day=1)]
        ]
    if host == LABOUR:
        if jobs := labour_tables.period(query):
            return [
                f"{labour_tables.ROOT}{d:%m%d%Y}.pdf"
                for d in labour_tables.candidate_days(jobs, end)
            ]
        if period := ppi_period(query, end.isoformat()):
            first = period.replace(
                day=monthrange(period.year, period.month)[1]
            ) + timedelta(days=1)
            dates = calendar_dates(query, end) + [
                first.replace(day=d) for d in (14, 15, 13, 16, 12, 11, 17, 18, 10)
            ]
            return [
                f"https://{LABOUR}{PPI_PATH}{d:%m%d%Y}.pdf"
                for d in dict.fromkeys(dates)
                if d <= end and d.replace(day=1) == first and d.weekday() < 5
            ][:6]
        if CPI_QUERY.search(query):
            return _cpi_urls(query, end)
        if PPI_QUERY.search(query):
            return []
        first = end.replace(day=1)
        leads = []
        for month in (first, (first - timedelta(days=1)).replace(day=1)):
            friday = month + timedelta(days=(4 - month.weekday()) % 7)
            leads.extend(
                f"https://{LABOUR}{JOBS_PATH}{d:%m%d%Y}.pdf"
                for d in (
                    friday,
                    friday + timedelta(days=7),
                    friday - timedelta(days=1),
                )
                if d <= end and d.month == month.month
            )
        return leads
    if host == FED and (
        wants_projections(query)
        or re.search(
            r"FOMC|policy rate|funds|rate decision|target range|monetary policy",
            query,
            re.IGNORECASE,
        )
    ):
        start = end - timedelta(days=52)
        through = end
        months = re.findall(r"\b([A-Za-z]{3,9} 20\d{2})\b", query)
        for phrase in months:
            for fmt in ("%B %Y", "%b %Y"):
                try:
                    first = datetime.strptime(phrase, fmt).date()
                except ValueError:
                    continue
                start = first
                through = min(
                    end, first.replace(day=monthrange(first.year, first.month)[1])
                )
                break
            else:
                continue
            break
        if wants_projections(query) and (named := _meeting_month(query)):
            start = named
            through = min(
                end, named.replace(day=monthrange(named.year, named.month)[1])
            )
            if start > through:
                return []
        days = [through - timedelta(days=i) for i in range((through - start).days + 1)]
        # Scheduled meetings usually end on Wednesday. Explicit dates and other recent
        # weekdays also cover off-cycle announcements. Only verified statements are admitted.
        sequence = dict.fromkeys(
            calendar_dates(query, end)
            + [d for d in days if d.weekday() == 2]
            + days[:7]
        )
        leads = []
        for d in sequence:
            if wants_projections(query) and not start <= d <= through:
                continue
            leads.append(
                f"https://{host}/monetarypolicy/files/monetary{d:%Y%m%d}a1.pdf"
            )
            if wants_projections(query) and d.month in (3, 6, 9, 12):
                leads.append(f"https://{host}{SEP_PATH}{d:%Y%m%d}.pdf")
        return leads[:14]
    if host == "www.bea.gov" and re.search(
        r"gdp|gross domestic product", query, re.IGNORECASE
    ):
        month = end.replace(day=1)
        urls = []
        for _ in range(3):
            quarter_start = month.replace(month=(month.month - 1) // 3 * 3 + 1)
            period = quarter_start - timedelta(days=1)
            stage = ("adv", "2nd", "3rd")[(month.month - 1) % 3]
            root = f"https://{host}/sites/default/files/{month:%Y-%m}/gdp{(period.month - 1) // 3 + 1}q{period:%y}"
            urls.extend(f"{root}{sep}{stage}.pdf" for sep in ("-", "_"))
            month = month - timedelta(days=1)
            month = month.replace(day=1)
        return urls
    if host not in {ROUTES[0][1], ROUTES[1][1]} or not EARNINGS.search(query):
        return []
    explicit = calendar_dates(query, end)
    recent = [end - timedelta(days=i) for i in range(15)]
    if host == ROUTES[0][1]:
        days = list(
            dict.fromkeys(
                explicit + [d for d in recent if d.weekday() == 5] + recent[:5]
            )
        )[:8]
        return [f"https://{host}/news/{d.strftime('%b%d%y').lower()}.pdf" for d in days]
    days = list(dict.fromkeys(explicit + [d for d in recent if d.weekday() < 5]))[:7]
    return [f"https://{host}/ir/pdf/{d.year}/{d:%y%m%d}e.pdf" for d in days]


def substantive(host, query, passages):
    if host == FED and wants_projections(query):
        # The policy decision and the projections are different documents.
        # The second can arrive first in the search results.
        named = _meeting_month(query)
        if not any(
            p.edition.startswith(f"https://{FED}{SEP_PATH}")
            and p.locator == "p. 2"
            and (not named or p.available.startswith(named.isoformat()[:7]))
            for p in passages
        ):
            return False
    if host == LABOUR and CPI_QUERY.search(query):
        return any(
            urlsplit(p.edition).path.startswith(CPI_PATH)
            and p.locator == "p. 1"
            and cpi_reference(p.edition, p.available, query)
            for p in passages
        )
    if host == FED and re.search(
        r"FOMC|target range|rate decision|policy rate|federal funds|rate (?:hold|pause)",
        query,
        re.IGNORECASE,
    ):
        return any(
            re.search(
                r"(?:committee|FOMC) (?:decided|voted|agreed) to", p.text, re.IGNORECASE
            )
            and "target range" in p.text.casefold()
            for p in passages
        )
    if host not in {ROUTES[0][1], ROUTES[1][1]} or not EARNINGS.search(query):
        return True
    return any(
        re.search(
            r"(?:operating (?:earnings|income|profit)|net (?:earnings|income|sales)|underwriting earnings)",
            p.text,
            re.IGNORECASE,
        )
        and re.search(r"\d[\d,.]+", p.text)
        for p in passages
    )


SNB = "www.snb.ch"
SNB_INDEX = f"https://{SNB}/en/the-snb/mandates-goals/monetary-policy/decisions"
_SNB_PATH = (
    r"/publications/communication/press-releases(?:/(20\d\d)|-restricted)/pre_(20\d{6})"
)
_SNB_ASSET = "/public/asset/en/www-snb-ch"
_SNB_QUARTER = re.compile(
    r"\b(?:(\d{1,2}) )?(March|June|September|December|Q[1-4])\b"
    r"(?: (\d{1,2})\b,?)?(?: (20\d\d)\b)?",
    re.IGNORECASE,
)


def snb_periods(question, cutoff):
    """Only use dates explicitly named in a comparison, never a forecast outcome."""
    # Comparison instructions can follow an initial question. Stop at
    # the prospective clause, not the first question mark.
    history = re.split(
        r"\b(?:will|would|what are the odds|how likely|do you expect|"
        r"(?:is|are)\b[^.?!]{0,100}\b(?:likely|expected|going to))\b",
        question,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    if (
        not re.search(r"\b(?:Swiss National Bank|SNB)\b", history, re.IGNORECASE)
        or not re.search(
            r"\b(?:assessments?|monetary policy|policy rates?|inflation forecasts?)\b",
            history,
            re.IGNORECASE,
        )
        or not re.search(
            r"\b(?:compar\w*|differ\w*|chang\w*|shift\w*|revis\w*|versus|vs|relative|between|from|contrast\w*|across|and)\b",
            history,
            re.IGNORECASE,
        )
    ):
        return ()
    matches = list(_SNB_QUARTER.finditer(history))
    years = {m[4] for m in matches if m[4]}
    if len(matches) != 2 or not years:
        return ()
    periods = []
    for m in matches:
        month = m[2].title()
        if month.startswith("Q"):
            if m[1] or m[3]:
                return ()
            month = month_name[3 * int(month[1])]
        year = m[4] or next(iter(years))
        if m[1] and m[3]:
            return ()
        stamp = m[1] or m[3]
        try:
            d = datetime.strptime(f"{stamp or 1} {month} {year}", "%d %B %Y").date()
        except ValueError:
            return ()
        if d.isoformat() > cutoff:
            return ()
        periods.append(d.isoformat() if stamp else d.isoformat()[:7])
    return tuple(sorted(periods)) if periods[0][:7] != periods[1][:7] else ()


def snb_links(raw, periods, cutoff):
    """Only the official index supplies leads. Do not expose index text or undated links."""
    from html.parser import HTMLParser

    by_period = {period: set() for period in periods}

    class Links(HTMLParser):
        def handle_starttag(self, tag, attrs):
            if tag != "a":
                return
            hrefs = [v for k, v in attrs if k == "href" and v]
            if len(hrefs) != 1:
                return
            href = hrefs[0].removeprefix("https://" + SNB)
            m = re.fullmatch("/en" + _SNB_PATH, href)
            if not m:
                return
            url = f"https://{SNB}{_SNB_ASSET}{href[3:]}/publications0_en/pre_{m[2]}.en.pdf"
            if date := macro_lead(url, cutoff):
                for period, urls in by_period.items():
                    if date.isoformat().startswith(period):
                        urls.add(url)

    parser = Links()
    parser.feed(raw.decode("utf-8"))
    parser.close()
    return tuple(next(iter(group)) for group in by_period.values() if len(group) == 1)


def _snb_header(pub):
    when = f"{pub.day} {pub:%B %Y}"
    return (
        r"^Press release Page 1/[1-9]\d? Communications .{1,180}? "
        rf"(?:Zurich|Berne|Bern), {when} Monetary policy assessment of {when} "
        r"(?=Swiss National Bank .{1,95}?SNB policy rate)"
    )


def _snb_context(candidates, question, cutoff, seen, chars):
    periods = snb_periods(question, cutoff)
    if not periods:
        return
    pages = {}
    for p in candidates:
        if (
            p.publisher != "Swiss National Bank"
            or p.kind != "publisher_pdf"
            or urlsplit(p.edition).netloc != SNB
            or p.locator != "p. 1"
            or p.url != p.edition + "#page=1"
            or not p.page_views
            or p.text not in p.page_views[0]
            or not p.available.startswith(periods)
            or not (pub := macro_lead(p.edition, cutoff))
            or pub.isoformat() != p.available
        ):
            continue
        text = p.page_views[0]
        h = re.match(_snb_header(pub), text)
        if not h:
            continue
        body = text[h.end() :]
        sentences = re.split(r"(?<=[.!?]) (?=[A-Z])", body)
        forecast = re.search(
            r"\bThe (?:new )?conditional inflation forecast .{1,815}?(?= Global economic growth\b|$)",
            body,
        )
        parts = [sentences[0]]
        if (
            forecast
            and "average annual inflation" in forecast[0]
            and "SNB policy rate" in forecast[0]
        ):
            parts.append(forecast[0])
        else:
            parts.extend(
                s
                for s in sentences
                if "average annual inflation" in s
                or "assumption that the SNB policy rate" in s
            )
        parts.extend(
            s
            for s in sentences
            if re.search(
                r"foreign exchange market|foreign currency|further tightening|adjust its monetary policy|inflationary pressure",
                s,
                re.IGNORECASE,
            )
        )
        pages[p.edition] = (p, parts)
    # Interleave editions so the newest release cannot consume the entire allowance.
    for rank in range(max((len(parts) for _, parts in pages.values()), default=0)):
        for url in sorted(pages):
            p, parts = pages[url]
            if rank >= len(parts):
                continue
            text = parts[rank]
            if (
                len(text) > min(850, chars)
                or text not in p.page_views[0]
                or any(
                    old.edition == url and old.locator == p.locator and text in old.text
                    for old in seen
                )
            ):
                continue
            chars -= len(text)
            yield replace(p, text=text)


# Only release archives with a publication date in both the URL and the PDF
# qualify. No search result, current data table or calendar entry is evidence.
BLS_SERIES = {
    "eci": (r"\bemployment cost index\b", "Employment Cost Index"),
    "ximpim": (
        r"\b(?:import|export)(?: and (?:export|import))? prices?\b",
        "Import and Export Price Indexes",
    ),
    "prod2": (
        (
            r"\b(?:nonfarm business (?:sector )?(?:labou?r )?productivity|productivity and costs)\b"
            r"|\A(?=.*\bnon[- ]?farm business\b)(?=.*\bproductivity\b)(?=.*\b(?:hourly compensation|unit labou?r costs?)\b)"
        ),
        "Productivity and Costs",
    ),
}


def statistical_series(question):
    if not re.search(US, question, re.IGNORECASE):
        return None
    matches = [
        tag
        for tag, (pattern, _) in BLS_SERIES.items()
        if re.search(pattern, question, re.IGNORECASE | re.DOTALL)
    ]
    if (
        len(matches) != 1
        or CPI_QUERY.search(question)
        or PPI_QUERY.search(question)
        or labour_tables.period(question)
    ):
        return None
    return matches[0]


def statistical_leads(question, cutoff):
    """Look back only through recent business days for a dated first release."""
    tag = statistical_series(question)
    if not tag:
        return []
    end = datetime.strptime(cutoff, "%Y-%m-%d").date()
    dates = calendar_dates(question, end) + [end - timedelta(days=i) for i in range(12)]
    return [
        f"https://{LABOUR}/news.release/archives/{tag}_{d:%m%d%Y}.pdf"
        for d in dict.fromkeys(dates)
        if d <= end and d.weekday() < 5
    ][:8]


def employment_cost_tables(candidates, question, cutoff):
    """Read the seasonally adjusted all-worker rows with their own column labels."""
    if statistical_series(question) != "eci":
        return
    reports = {}
    for p in candidates:
        if (
            p.kind != "publisher_pdf"
            or p.publisher != "Bureau of Labor Statistics"
            or not p.page_views
            or not re.fullmatch(r"p\. [1-9]\d*", p.locator)
            or p.url != p.edition + "#page=" + p.locator[3:]
            or not p.edition.startswith(
                "https://www.bls.gov/news.release/archives/eci_"
            )
        ):
            continue
        pub = macro_lead(p.edition, cutoff)
        if pub and pub.isoformat() == p.available:
            reports.setdefault(pub, {})[p.locator] = p
    if not reports:
        return
    pub = max(reports)
    pages = reports[pub]
    if "p. 1" not in pages or not statistical_title(
        "eci", pub, pages["p. 1"].page_views[0]
    ):
        return
    ref = pub.replace(day=1) - timedelta(days=1)
    labels = []
    for _ in range(9):
        labels.append(ref.strftime("%b. %Y"))
        ref = ref.replace(
            day=1,
            month=ref.month - 3 if ref.month > 3 else 12,
            year=ref.year - int(ref.month == 3),
        )
    # Two period levels, followed by nine successive three-month rates.
    columns = " ".join([labels[1], labels[0], *reversed(labels)])
    for p in sorted(pages.values(), key=lambda p: int(p.locator[3:])):
        text = p.page_views[0]
        header = re.match(
            r"Table ([123])\. Employment Cost Index for (total compensation|wages and salaries|bene(?:fi|ﬁ)ts), "
            r"by occupational group and industry1?(?: — Continued)? \[Seasonally adjusted\] "
            r"Occupational group and industry Indexes \(Dec\. ?2005=100\) Percent changes for 3-months ended- "
            + re.escape(columns),
            text,
        )
        if (
            not header
            or header[2].replace("ﬁ", "fi")
            != ("total compensation", "wages and salaries", "benefits")[
                int(header[1]) - 1
            ]
        ):
            continue
        rows = list(
            re.finditer(
                r"(?:Civilian|Private industry|State and local government) workers All workers[12]?(?:\. ){4,55}"
                r"\d{2,3}\.\d \d{2,3}\.\d(?: [−-]?\d{1,2}\.\d){9}(?![\d.]| (?!1 Includes workers )[−-]?\d)",
                text,
            )
        )
        if rows:
            yield replace(p, text=header[0])
            for row in rows:
                yield replace(p, text=row[0])


def statistical_title(tag, pub, header):
    """Require the agency identifier, dated embargo and the right reference period."""
    header = header[:3400]
    if not re.search(
        rf"\bembargoed until.{{1,85}}?\b{pub:%A}, {pub:%B} {pub.day}, {pub:%Y}\b",
        header,
        re.IGNORECASE,
    ):
        return None
    if (
        not re.search(rf"\bUSDL[- ]{pub:%y}-\d{{4}}\b", header)
        or "Bureau of Labor Statistics" not in header
    ):
        return None
    _, title = BLS_SERIES[tag]
    if tag == "prod2":
        match = re.search(
            r"PRODUCTIVITY AND COSTS (First|Second|Third|Fourth) Quarter (20\d\d), Preliminary\b",
            header,
        )
        if not match or "www.bls.gov/productivity" not in header:
            return None
        quarter = ["First", "Second", "Third", "Fourth"].index(match[1]) + 1
        end = datetime(int(match[2]), quarter * 3, 1).date()
        end = end.replace(day=monthrange(end.year, end.month)[1])
        if not 20 <= (pub - end).days <= 55:
            return None
        return f"{title}, {match[1]} Quarter {match[2]}, Preliminary, released {pub}"
    last = pub.replace(day=1) - timedelta(days=1)
    if tag == "eci":
        if last.month not in (3, 6, 9, 12) or "www.bls.gov/eci" not in header:
            return None
        suffix = r"Compensation costs for civilian workers"
    else:
        if "www.bls.gov/mxp" not in header:
            return None
        suffix = r"Prices for U\.S\. imports"
    if re.search(rf"\b{title} [–—-] {last:%B %Y} {suffix}\b", header, re.IGNORECASE):
        return f"{title}, {last:%B %Y}, released {pub}"
    return None


def macro_lead(url, cutoff):
    """Identify a publication series. A month in a URL does not supply a release day."""
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.query
        or parsed.fragment
        or parsed.hostname != parsed.netloc
    ):
        return None
    try:
        if parsed.hostname == SNB:
            match = re.fullmatch(
                r"https://www\.snb\.ch"
                + _SNB_ASSET
                + _SNB_PATH
                + r"/publications0_en/pre_\2\.en\.pdf",
                url,
            )
            if not match or (match[1] and match[1] != match[2][:4]):
                return None
            date = datetime.strptime(match[2], "%Y%m%d").date()
            return (
                date
                if date.month in (3, 6, 9, 12) and date.isoformat() <= cutoff
                else None
            )
        if parsed.hostname == FED:
            match = re.fullmatch(re.escape(SEP_PATH) + r"(20\d{6})\.pdf", parsed.path)
            if match:
                d = datetime.strptime(match[1], "%Y%m%d").date()
                if d.month in (3, 6, 9, 12) and d.isoformat() <= cutoff:
                    return d
        if parsed.hostname == CENSUS:
            match = re.fullmatch(
                re.escape(CONSTRUCTION + ISSUE) + r"(20\d{4})\.pdf", parsed.path
            )
            if match:
                month = datetime.strptime(match[1], "%Y%m").date()
                return month if month.isoformat()[:7] < cutoff[:7] else None
        if parsed.hostname == BANK:
            match = re.fullmatch(
                BANK_PATH
                + r"(20\d\d)/monetary-policy-summary-and-minutes-([a-z]+)-\1\.pdf",
                parsed.path,
            )
            if match:
                month = datetime.strptime(match[2] + " " + match[1], "%B %Y").date()
                return month if month.isoformat() <= cutoff else None
        if parsed.hostname == LABOUR:
            series = re.fullmatch(
                r"/news\.release/archives/([a-z0-9]+)_(\d{8})\.pdf", parsed.path
            )
            if series and series[1] in BLS_SERIES:
                pub = datetime.strptime(series[2], "%m%d%Y").date()
                return pub if pub.isoformat() <= cutoff else None
            match = re.fullmatch(
                rf"(?:{re.escape(JOBS_PATH)}|{re.escape(CPI_PATH)})(\d{{8}})\.pdf",
                parsed.path,
            )
            if match:
                d = datetime.strptime(match[1], "%m%d%Y").date()
                return d if d.isoformat() <= cutoff else None
    except ValueError:
        return None
    return None


def cpi_reference(url, available, question):
    """A CPI edition reports on the month before its verified publication day."""
    release = macro_lead(url, available)
    if not release or release.isoformat() != available:
        return None
    month = (release.replace(day=1) - timedelta(days=1)).replace(day=1)
    if month in _cpi_months(question, release):
        return month
    return None


def cpi_headline(text, month):
    # Some BLS editions split individual words in the PDF text layer. Only the
    # check uses folded whitespace. The delivered excerpt remains verbatim.
    return re.search(
        rf"CONSUMERPRICEINDEX[–—-]{month:%B%Y}(?:The)?"
        r"ConsumerPriceIndexforAllUrbanConsumers\(CPI-U\)"
        r"(?:(?:rose|increased|fell|decreased|declined)\d+(?:\.\d+)?percent|wasunchanged)"
        rf"in{month:%B}onaseasonallyadjustedbasis",
        "".join(text.split()),
        re.IGNORECASE,
    )


def _sep_dateline(pub):
    eastern = ZoneInfo("America/New_York")
    zone = datetime(pub.year, pub.month, pub.day, 14, tzinfo=eastern).tzname()
    return rf"F ?or release at 2:00 p\.m\., {zone}, {pub:%B} {pub.day}, {pub.year}"


@dataclass(frozen=True)
class ProjectionTable:
    """The two annual vectors exclude the separate longer-run median."""

    years: tuple[int, ...]
    current: tuple[str, ...]
    previous: tuple[str, ...]
    excerpts: tuple[str, ...]

    def pair(self, year):
        if year not in self.years:
            return None
        index = self.years.index(year)
        if index >= len(self.previous):
            return None
        return self.current[index], self.previous[index]


def _annual_medians(row, count):
    """Reject a missing cell, an interval in a median column or a shifted row."""
    cells = row.split()
    if len(cells) != count * 3:
        return None
    for i in range(count):
        median = cells[i]
        if not re.fullmatch(r"\d+\.\d", median):
            return None
        for offset in (count, 2 * count):
            value = cells[i + offset]
            if not re.fullmatch(r"\d+\.\d(?:[–-]\d+\.\d)?", value):
                return None
            bounds = re.split("[–-]", value)
            if not float(bounds[0]) <= float(median) <= float(bounds[-1]):
                return None
    return tuple(cells[: count - 1])


def _projection_layout(pub):
    width = 4 if pub.month in (9, 12) else 3
    years = tuple(range(pub.year, pub.year + width))
    columns = " ".join(map(str, years)) + " Longer run"
    heading = (
        _sep_dateline(pub)
        + r" T ?able 1\. Economic projections of Federal Reserve Board members and "
        r"Federal Reserve Bank presidents, under their individual assumptions of "
        rf"projected appropriate monetary policy, {pub:%B %Y} "
        r"Median1 Cen ?tral Tendency2 Range3 " + re.escape(" ".join([columns] * 3))
    )
    previous = pub.replace(
        year=pub.year - int(pub.month == 3), month=pub.month - 3 or 12, day=1
    )
    rows = (
        r"Memo: Projected appropriate policy path Federal funds rate ([\d. –-]+) "
        rf"{previous:%B} projection ([\d. –-]+) V ?ariable P ?ercent"
    )
    basis = (
        r"The projections for the federal funds rate are the value of the midpoint "
        r"of the projected appropriate target range for the federal funds rate or "
        r"the projected appropriate target level for the federal funds rate at the "
        r"end of the speci(?:fi|ﬁ)ed calendar year or over the longer run\. "
        rf"The {previous:%B} projections were made in conjunction with the meeting "
        rf"of the Federal Open Market Committee on {previous:%B} \d{{1,2}}[–-]\d{{1,2}}, {previous.year}\."
    )
    return years, (heading, rows, basis), previous


def _projection_vectors(pub, years, heading, rows, basis):
    width = len(years)
    current = _annual_medians(rows[1], width + 1)
    # September adds the furthest calendar year. The previous row has a blank
    # there, followed by its longer-run median. Never shift that value left.
    prior = _annual_medians(rows[2], width + 1 - int(pub.month == 9))
    if not current or not prior:
        return None
    return ProjectionTable(years, current, prior, (heading[0], rows[0], basis[0]))


def projection_table(pub, text):
    """Validate the rotated Table 1 in the original reading order on page two."""
    if pub.month not in (3, 6, 9, 12):
        return None
    years, (header, rates, definition), _ = _projection_layout(pub)
    heading = re.match(header + r"(?= Change in real GDP )", text)
    if not heading or text.count("Memo: Projected appropriate policy path") != 1:
        return None
    rows = re.search(rates + r"(?= Note:)", text)
    basis = re.search(definition, text)
    if not rows or not basis or not heading.end() < rows.start() < basis.start():
        return None
    return _projection_vectors(pub, years, heading, rows, basis)


def projection_median(pid, passages, witnesses, literal, display, cutoff):
    """Bind one rate to its exact meeting, year and median in the cited excerpts."""
    row = passages[pid]
    url = row.get("edition", "")
    if not url.startswith(f"https://{FED}{SEP_PATH}"):
        return False
    pub = macro_lead(url, cutoff)
    if not pub or row.get("available") != pub.isoformat():
        return False
    years, patterns, previous = _projection_layout(pub)
    parts = []
    for n, pattern in enumerate(patterns):
        matches = []
        for ident, quotes in witnesses.items():
            p = passages[ident]
            if not (
                p.get("kind") == "publisher_pdf"
                and p.get("publisher") == "Federal Reserve"
                and p.get("locator") == "p. 2"
                and p.get("edition") == url
                and p.get("available") == pub.isoformat()
                and p.get("url") == url + "#page=2"
                and (n != 1 or ident == pid)
            ):
                continue
            m = re.fullmatch(pattern, p["text"])
            if m and any(q in p["text"] and (n != 1 or literal in q) for q in quotes):
                matches.append(m)
        if len(matches) != 1:
            return False
        parts.append(matches[0])
    table = _projection_vectors(pub, years, *parts)
    targets = re.findall(r"\b20\d\d\b", display)
    months = re.findall(
        r"\b(?:March|June|September|December)\b", display, re.IGNORECASE
    )
    if (
        not table
        or len(targets) != 1
        or len(months) != 1
        or not re.search(
            r"\b(?:year[- ]end |end (?:of )?|end-)(?:calendar year )?20\d\d\b|\b20\d\d year[- ]end\b",
            display,
            re.IGNORECASE,
        )
        or not re.search(r"\bmedian\b", display, re.IGNORECASE)
        or not re.search(r"\bfederal funds (?:rate|target)\b", display, re.IGNORECASE)
        or re.search(
            r"\b(?:range|longer.run|central tendency)\b", display, re.IGNORECASE
        )
    ):
        return False
    # September introduces a further calendar year absent from the prior row.
    # Its current median is usable on its own. Never shift the longer-run column.
    vector = {
        pub.strftime("%B").lower(): table.current,
        previous.strftime("%B").lower(): table.previous,
    }.get(months[0].lower(), ())
    return dict(zip(table.years, vector)).get(int(targets[0])) == literal


def macro_edition(url, cutoff, lead, header):
    """Read actual release date, not the earlier MPC meeting or the payroll reference month."""
    host = urlsplit(url).hostname
    title = None
    if host == SNB:
        owner, zone = "Swiss National Bank", "Europe/Zurich"
        pub = lead
        if (
            not pub
            or macro_lead(url, cutoff) != pub
            or not re.match(_snb_header(pub), header)
            or "inflation forecast" not in header
        ):
            return None
        title = f"{owner} Monetary policy assessment of {pub.day} {pub:%B %Y}"
    elif host == FED:
        owner, zone = "Federal Reserve", "America/New_York"
        pub = lead
        if (
            not pub
            or macro_lead(url, cutoff) != pub
            or not re.match(
                _sep_dateline(pub)
                + r" Summary of Economic Projections In conjunction with the "
                r"Federal Open Market Committee \(FOMC\) meeting held on "
                + rf"{pub:%B} \d{{1,2}}[–-]{pub.day}, {pub.year}\b",
                header,
            )
        ):
            return None
        title = (
            f"{owner} Summary of Economic Projections, {pub:%B} {pub.day}, {pub.year}"
        )
    elif host == CENSUS:
        owner, zone = "U.S. Census Bureau", "America/New_York"
        announcement = re.search(
            r"\bFOR RELEASE AT [^,]{1,45}, [A-Z]+, ([A-Z]+ \d{1,2}, 20\d\d) "
            r"MONTHLY NEW RESIDENTIAL CONSTRUCTION, ([A-Z]+ 20\d\d) "
            r"Release Number: \S+ ([A-Z]+ \d{1,2}, 20\d\d)\b",
            header[:700],
            re.IGNORECASE,
        )
        if not announcement or "U.S. Census Bureau" not in header[:850]:
            return None
        try:
            pub = datetime.strptime(announcement[1], "%B %d, %Y").date()
            reference = datetime.strptime(announcement[2], "%B %Y").date()
            repeated = datetime.strptime(announcement[3], "%B %d, %Y").date()
        except ValueError:
            return None
        if not (
            macro_lead(url, cutoff) == reference == lead
            and pub == repeated
            and pub.replace(day=1) > reference
        ):
            return None
    elif host == BANK:
        owner, zone = "Bank of England", "Europe/London"
        match = re.fullmatch(
            r"Monetary Policy Summary and minutes of the Monetary Policy Committee meeting ending on (\d{1,2} [A-Za-z]+ 20\d\d) (\d{1,2} [A-Za-z]+ 20\d\d)",
            header,
        )
        if not match:
            return None
        try:
            meeting, pub = [
                datetime.strptime(x, "%d %B %Y").date() for x in match.groups()
            ]
        except ValueError:
            return None
        if not meeting <= pub or pub.replace(day=1) != lead:
            return None
    elif host == LABOUR:
        owner, zone = "Bureau of Labor Statistics", "America/New_York"
        pub = lead
        series = urlsplit(url).path.rsplit("/", 1)[-1].partition("_")[0]
        if series in BLS_SERIES:
            if (
                not pub
                or macro_lead(url, cutoff) != pub
                or not (title := statistical_title(series, pub, header))
            ):
                return None
            title = f"{owner} {title}"
        elif urlsplit(url).path.startswith(labour_tables.PATH):
            if (
                not pub
                or labour_tables.release(url, cutoff) != pub
                or not (ref := labour_tables.headline(header, pub))
            ):
                return None
            title = (
                f"{owner} Job Openings and Labor Turnover, {ref:%B %Y}, released {pub}"
            )
        elif urlsplit(url).path.startswith(PPI_PATH):
            if not pub or ppi_lead(url, cutoff) != pub or not ppi_headline(header, pub):
                return None
            month = pub.replace(day=1) - timedelta(days=1)
            title = f"{owner} Producer Price Indexes, {month:%B %Y}, released {pub}"
        elif (
            not pub
            or macro_lead(url, cutoff) != pub
            or not re.search(
                rf"embargoed until.{{1,95}}\b{pub:%B} {pub.day}, {pub:%Y}\b",
                header[:300],
                re.IGNORECASE,
            )
        ):
            return None
        elif urlsplit(url).path.startswith(CPI_PATH):
            month = pub.replace(day=1) - timedelta(days=1)
            if not cpi_headline(header[:850], month):
                return None
            title = f"{owner} Consumer Price Index, {month:%B %Y}, released {pub}"
        elif not re.search(r"THE EMPLOYMENT SITUATION", header[:850], re.IGNORECASE):
            return None
    else:
        return None
    if pub.isoformat() > cutoff:
        return None
    return {
        "id": url.rsplit("/", 1)[-1],
        "date": pub.isoformat(),
        "available": pub.isoformat(),
        "title": title or f"{owner} release of {pub}",
        "url": url,
        "zone": zone,
        "publisher": owner,
    }


def _cpi_context(candidates, question, cutoff, seen, chars):
    """Retain the original dated CPI-U narrative, never a detached rate or chart."""
    editions = {}
    for p in [*seen, *candidates]:
        if (
            p.kind == "publisher_pdf"
            and p.available <= cutoff
            and p.edition.startswith(f"https://{LABOUR}{CPI_PATH}")
            and p.locator in {"p. 1", "p. 2", "p. 3", "p. 4"}
            and (month := cpi_reference(p.edition, p.available, question))
        ):
            editions.setdefault((month, p.edition), []).append(p)
    for (month, url), pages in sorted(editions.items(), reverse=True):
        headline = next(
            (p for p in pages if p.locator == "p. 1" and cpi_headline(p.text, month)),
            None,
        )
        if not headline:
            continue
        if headline not in seen:
            if len(headline.text) > chars:
                return
            yield headline
            seen.append(headline)
            chars -= len(headline.text)
        # Monthly and annual movements often have opposite signs. Require a
        # month next to the rate and keep the full qualifying source passage.
        change = (
            r"(?:rose|increased|fell|declined|decreased) \d+(?:\.\d+)? percent"
            r"|was unchanged"
        )
        for component in (
            r"shelter index|index for shelter",
            r"(?<!food and )energy index|index for energy",
            r"index for all items less food and energy|all items less food and energy index",
            r"gasoline index|index for gasoline",
        ):
            pattern = re.compile(
                rf"\b(?:{component}) (?:{change}) (?:in {month:%B}|over the month)\b",
                re.IGNORECASE,
            )
            if any(p.edition == url and pattern.search(p.text) for p in seen):
                continue
            eligible = [
                p for p in pages if pattern.search(p.text) and len(p.text) <= chars
            ]
            if eligible:
                pick = max(
                    eligible,
                    key=lambda p: (
                        f"in {month:%B}" in pattern.search(p.text)[0],
                        "gasoline index" in p.text.lower(),
                        -len(p.text),
                    ),
                )
                yield pick
                seen.append(pick)
                chars -= len(pick.text)
        return


def _projection_context(candidates, question, cutoff, seen, chars):
    """Keep one same-edition set of unaltered page excerpts or none at all."""
    named = _meeting_month(question)
    pages = {}
    for p in candidates:
        if (
            p.kind == "publisher_pdf"
            and p.publisher == "Federal Reserve"
            and p.locator == "p. 2"
            and p.edition.startswith(f"https://{FED}{SEP_PATH}")
            and p.url == p.edition + "#page=2"
            and (pub := macro_lead(p.edition, cutoff))
            and pub.isoformat() == p.available
            and (not named or pub.replace(day=1) == named)
            and any(p.text in view for view in p.page_views)
        ):
            if pub in pages and pages[pub].page_views != p.page_views:
                return
            pages[pub] = p
    if not pages:
        return
    pub = max(pages)
    p = pages[pub]
    table = projection_table(pub, p.page_views[0])
    if not table or any(
        table.pair(year) is None for year in _comparison_years(question)
    ):
        return
    parts = [
        replace(p, text=text)
        for text in table.excerpts
        if not any(
            other.edition == p.edition
            and other.locator == p.locator
            and text == other.text
            for other in seen
        )
    ]
    if sum(len(part.text) for part in parts) <= chars:
        yield from parts


_ONS_RETAIL = re.compile(
    r"https://web\.archive\.org/web/(\d{14})(id_)?/https://www\.ons\.gov\.uk/"
    r"businessindustryandtrade/retailindustry/bulletins/retailsales/([a-z]+20\d\d)/pdf"
)
_ONS_TABLES = {
    "KPSA3": ("ON PREVIOUS MONTH", "J5EC J45W IEEZ IEFC IEEW IEFO IEFR IEFF J5DL JO6C"),
    "KPSA4": (
        "3 MONTHS ON PREVIOUS 3 MONTHS",
        "J5EG J45R IEFA IEFD IEEX IEFP IEFS IEFG J5DR JO6D",
    ),
}
_ONS_COLUMNS = (
    "all incl fuel, all excl fuel, food, total non-food, non-specialised, "
    "clothing, household goods, other, non-store retailing, fuel"
)


def _ons_period(question, url, cutoff, *, raw=False):
    m = _ONS_RETAIL.fullmatch(url)
    if (
        not m
        or bool(m[2]) != raw
        or not re.search(
            r"\b(?:Great Britain|British|UK|United Kingdom|ONS)\b",
            question,
            re.IGNORECASE,
        )
        or not re.search(r"\bretail sales\b", question, re.IGNORECASE)
    ):
        return None
    dates = re.findall(
        rf"\b({_MONTH} 20\d\d)\b", question.partition("?")[0], re.IGNORECASE
    )
    if len(dates) != 1 or dates[0].replace(" ", "").lower() != m[3]:
        return None
    period = datetime.strptime(dates[0], "%B %Y").date()
    try:
        captured = datetime.strptime(m[1], "%Y%m%d%H%M%S").date()
    except ValueError:
        return None
    following = period.replace(
        day=monthrange(period.year, period.month)[1]
    ) + timedelta(days=1)
    if captured.isoformat() <= cutoff and captured.replace(day=1) == following:
        return period


def _ons_row(lines, period):
    """Accept one published volume series in its declared order, above the revision panel."""
    if not lines or lines[0] not in _ONS_TABLES:
        return None
    basis, codes = _ONS_TABLES[lines[0]]
    if (
        len(lines) < 14
        or lines[1:3]
        != [
            "RETAIL SALES INDEX: VOLUME SEASONALLY ADJUSTED",
            "PERCENTAGE CHANGE " + basis,
        ]
        or lines.count(codes) != 1
    ):
        return None
    start = lines.index(codes)
    if "AGG 21 AGG 21X AGG 1 AGG 12 47.19 AGG 5 AGG 7 AGG 13 AGG 14 47.30" not in lines[
        3:start
    ] or "Non-store" not in " ".join(lines[3:start]):
        return None
    stops = [
        i for i, line in enumerate(lines) if line.startswith("Revision to percentage ")
    ]
    if len(stops) != 1 or stops[0] <= start + 1:
        return None
    rows = lines[start + 1 : stops[0]]
    year_starts = [
        i for i, line in enumerate(rows) if line.startswith(f"{period.year} Jan ")
    ]
    if len(year_starts) != 1:
        return None
    current = rows[year_starts[0] :]
    if len(current) != period.month:
        return None
    for month, line in enumerate(current, 1):
        prefix = (
            (f"{period.year} " if month == 1 else "")
            + period.replace(month=month).strftime("%b")
            + " "
        )
        if not line.startswith(prefix):
            return None
    if not re.fullmatch(
        r"(?:20\d\d )?[A-Z][a-z]{2}(?: [−-]?\d+\.\d+){10}", current[-1]
    ):
        return None
    return " ".join(lines[: start + 1]), current[-1]


@lru_cache(maxsize=2)
def _ons_pages(raw, period, available):
    from io import BytesIO

    from pypdf import PdfReader

    pdf = PdfReader(BytesIO(raw), strict=False)
    if not 1 <= len(pdf.pages) <= 320:
        return ()
    cover = " ".join((pdf.pages[0].extract_text() or "").split())
    release = re.search(r"Release date: (\d{1,2} \w+ 20\d\d)\b", cover)
    if not release or f"Retail sales, Great Britain: {period:%B %Y}" not in cover:
        return ()
    try:
        printed = datetime.strptime(release[1], "%d %B %Y").date()
    except ValueError:
        return ()
    if (
        printed <= period.replace(day=monthrange(period.year, period.month)[1])
        or printed.isoformat() > available
    ):
        return ()
    found = {}
    for page_no, page in enumerate(pdf.pages[1:], 2):
        lines = [
            " ".join(line.split())
            for line in (page.extract_text() or "").splitlines()
            if line.strip()
        ]
        text = " ".join(lines)
        if (
            text.startswith(f"Page {page_no} of ")
            and f"{period:%B %Y}" in text
            and "sales volumes" in text.lower()
            and f"three months to {period:%B %Y}" in text
        ):
            for sentence in re.split(r"(?<=[.!?]) ", text):
                if (
                    f"three months to {period:%B %Y}" in sentence
                    and "%" in sentence
                    and "three months"
                    in sentence.split(f"three months to {period:%B %Y}")[-1]
                ):
                    found.setdefault("trend", []).append((page_no, text, (sentence,)))
                    break
        if pair := _ons_row(lines, period):
            found.setdefault(lines[0], []).append((page_no, text, pair))
    return tuple(
        (key, *entries[0])
        for key, entries in found.items()
        if key == "trend" or len(entries) == 1
    )


def ons_retail_context(saved, result, question, cutoff):
    """Use only hash-matched original PDF bytes, retaining one witness per physical page."""
    from scripts.focused_archive import check_source

    from .evidence import Passage, digest

    if result["request"]["max_date"] != cutoff:
        return []
    out, seen = [], set()
    for item in result["sources"]:
        url = item["url"].partition("#:~:text=")[0]
        if item["kind"] != "wayback" or url not in saved or url in seen:
            continue
        period = _ons_period(question, url, cutoff)
        if not period:
            continue
        source = check_source(item, cutoff)
        raw = saved[url]
        if (
            not raw.startswith(b"%PDF-")
            or digest(raw) != source["proof"]["original_sha256"]
        ):
            continue
        seen.add(url)
        for key, page, text, parts in _ons_pages(raw, period, source["available"]):
            title = f"Retail sales, Great Britain: {period:%B %Y}"
            if key in _ONS_TABLES:
                title += f" | {key} | volume, seasonally adjusted | percentage change {_ONS_TABLES[key][0].lower()} | columns: {_ONS_COLUMNS}"
            for part in parts:
                if len(part) <= 850 and part in text:
                    out.append(
                        Passage(
                            title,
                            f"{url}#page={page}",
                            url,
                            "www.ons.gov.uk",
                            source["available"],
                            "publisher_pdf",
                            f"p. {page}",
                            part,
                            (text,),
                        )
                    )
    return out


def ons_percentage(passages, pid, literal, question, cutoff):
    """Return a single same-page unit witness for a verified ONS volume row."""
    row = passages[pid]
    url = row.get("edition", "")
    period = _ons_period(question, url, cutoff)
    if (
        not period
        or row.get("kind") != "publisher_pdf"
        or row.get("publisher") != "www.ons.gov.uk"
        or row.get("available", "").replace("-", "")
        != _ONS_RETAIL.fullmatch(url)[1][:8]
        or not re.fullmatch(r"p\. [1-9]\d*", row.get("locator", ""))
        or row.get("url") != url + "#page=" + row["locator"][3:]
    ):
        return None
    month = period.strftime("%Y %b" if period.month == 1 else "%b")
    text = row["text"]
    if (
        not re.fullmatch(month + r"(?: [−-]?\d+\.\d+){10}", text)
        or literal not in text.removeprefix(month).split()
    ):
        return None
    matches = []
    for key, (basis, codes) in _ONS_TABLES.items():
        if f" | {key} | " not in row.get("title", ""):
            continue
        label = "VOLUME SEASONALLY ADJUSTED PERCENTAGE CHANGE " + basis
        for other, head in passages.items():
            if (
                all(
                    head.get(k) == row.get(k)
                    for k in (
                        "edition",
                        "available",
                        "url",
                        "kind",
                        "title",
                        "locator",
                        "publisher",
                    )
                )
                and head["text"].startswith(key + " RETAIL SALES INDEX: " + label + " ")
                and head["text"].endswith(" " + codes)
                and "AGG 21 AGG 21X AGG 1 AGG 12 47.19 AGG 5 AGG 7 AGG 13 AGG 14 47.30 "
                in head["text"]
            ):
                matches.append((other, label))
    return matches[0] if len(matches) == 1 else None


def _ons_context(candidates, question, cutoff, seen, chars):
    groups = {}
    for p in candidates:
        period = _ons_period(question, p.edition, cutoff)
        if (
            not period
            or p.publisher != "www.ons.gov.uk"
            or p.available > cutoff
            or p.available.replace("-", "") != _ONS_RETAIL.fullmatch(p.edition)[1][:8]
        ):
            continue
        if p.kind == "publisher_pdf" and p.page_views and p.text in p.page_views[0]:
            groups.setdefault((p.edition, p.locator, p.title), {})[p.text] = p
        elif (
            p.kind == "wayback"
            and f"three months to {period:%B %Y}" in p.text
            and "sales volumes" in p.text.lower()
            and "previous three months" in p.text
        ):
            groups.setdefault((p.edition, "legacy", p.title), {})[p.text] = p
    used = set()
    for (edition, locator, title), group in sorted(
        groups.items(), key=lambda kv: kv[0][1] == "legacy"
    ):
        key = next((k for k in _ONS_TABLES if f" | {k} | " in title), "trend")
        if key in used or (key != "trend" and len(group) != 2):
            continue
        if locator == "legacy":
            shortest = min(group, key=lambda v: (len(v), v))
            group = {shortest: group[shortest]}
        missing = [
            p
            for p in group.values()
            if not any(
                old.edition == edition
                and (key == "trend" or old.locator == locator)
                and p.text in old.text
                for old in seen
            )
        ]
        if sum(len(p.text) for p in missing) <= chars:
            used.add(key)
            for p in missing:
                chars -= len(p.text)
                yield p


_ABS_HOST = "www.abs.gov.au"
ABS_APPROVALS = "ABS Building Approvals release-day tables"
_APPROVAL_PATH = (
    "/statistics/industry/building-and-construction/building-approvals-australia/"
)


def approval_periods(question):
    history = question.partition("?")[0]
    if not re.search(
        r"\b(?:Australian?|(?-i:ABS))\b", question, re.IGNORECASE
    ) or not re.search(
        r"\b(?:dwelling|building|housing) approvals?\b", history, re.IGNORECASE
    ):
        return ()
    months = re.findall(rf"\b({_MONTH} 20\d\d)\b", history, re.IGNORECASE)
    if not 1 <= len(months) <= 2:
        return ()
    target = datetime.strptime(months[-1], "%B %Y").date()
    prior = (target - timedelta(days=1)).replace(day=1)
    if len(months) == 2 and datetime.strptime(months[0], "%B %Y").date() != prior:
        return ()
    return target, prior


def _approval_url(period):
    return f"https://{_ABS_HOST}{_APPROVAL_PATH}{period:%b-%Y}".lower()


def _approval_stamp(url, period, cutoff):
    match = _ABS_ARCHIVE.fullmatch(url)
    if (
        not match
        or match[2]
        or url != f"https://web.archive.org/web/{match[1]}/" + _approval_url(period)
    ):
        return None
    try:
        stamp = datetime.strptime(match[1], "%Y%m%d%H%M%S").date()
    except ValueError:
        return None
    end = period.replace(day=monthrange(period.year, period.month)[1])
    return (
        stamp
        if end < stamp <= end + timedelta(days=45) and stamp.isoformat() <= cutoff
        else None
    )


def approval_passage(raw, url, period, cutoff):
    """Check the dated edition and cross-check its key figures against both national series."""
    from .evidence import Passage, clean
    from .issuer_events import Contents

    stamp = _approval_stamp(url, period, cutoff)
    if not stamp or len(raw) > 3_000_000:
        return None
    body = raw.decode("utf-8", "replace")
    title = f"Building Approvals, Australia, {period:%B %Y} | Australian Bureau of Statistics"
    dates = re.findall(
        r'Released</div>\s*<div class="field__item">\s*(\d{1,2}/\d{2}/20\d\d)</div>',
        body,
    )
    if (
        re.findall(r"<title>([^<]+)</title>", body.partition("</head>")[0]) != [title]
        or re.findall(
            r'Reference period</div>\s*<div class="field__item">([^<]+)</div>', body
        )
        != [period.strftime("%B %Y")]
        or len(dates) != 1
        or dates[0].lstrip("0") != stamp.strftime("%d/%m/%Y").lstrip("0")
    ):
        return None
    heads = [
        f"{period:%B} key figures",
        "Dwelling units approved (a)",
        "Dwellings approved, by building type (a)",
    ]
    tables = {}
    for tag in re.findall(
        r"<table\b[^>]*>.*?</table>", body, re.IGNORECASE | re.DOTALL
    ):
        m = re.search(r"<caption>([^<]+)</caption>", tag)
        if not m or m[1] not in heads:
            continue
        if m[1] in tables or re.search(
            r"(?i)<(?:script|style)|\bhidden\b|display:\s*none", tag
        ):
            return None
        parsed = Contents(tag).tables
        if len(parsed) != 1:
            return None
        tables[m[1]] = parsed[0]
    if len(tables) != 3:
        return None
    summary, totals, split = (tables[k] for k in heads)
    if (
        len(summary) < 6
        or summary[:2]
        != [
            f"{period:%b %y} (no.) Monthly change (%) Yearly change (%)",
            "Seasonally adjusted",
        ]
        or summary[5] != "Trend"
        or not totals
        or totals[0]
        not in {
            "Seasonally adjusted Trend",
            "Seasonally adjusted (Dwellings approved no.) Trend (Dwellings approved no.)",
        }
        or split[:1]
        != [
            "Seasonally adjusted - Private sector houses (no.) Trend - Private sector houses (no.) Seasonally adjusted - Private sector dwellings excluding houses (no.) Trend - Private sector dwellings excluding houses (no.)"
        ]
    ):
        return None
    count = r"\d{1,3}(?:,\d{3})*"
    names = [
        "Total dwelling units approved",
        "Private sector houses",
        "Private sector dwellings excluding houses",
    ]
    for name, row in zip(names, summary[2:5]):
        if not re.fullmatch(re.escape(name) + rf" {count} -?\d+\.\d -?\d+\.\d", row):
            return None
    previous = period - timedelta(days=1)
    for table, width in ((totals, 2), (split, 4)):
        for when, row in zip((previous, period), table[-2:]):
            prefix = when.strftime("%b-%y")
            if not re.fullmatch(prefix + f"(?: {count}){{{width}}}", row):
                return None
            if sum(line.startswith(prefix + " ") for line in table) != 1:
                return None
    current = [totals[-1].split()[1], split[-1].split()[1], split[-1].split()[3]]
    if current != [line.split()[-3] for line in summary[2:5]]:
        return None
    text = clean(
        " | ".join(
            [
                f"Reference period {period:%B %Y}",
                "Released " + dates[0],
                heads[0],
                *summary[:5],
                heads[1],
                totals[0],
                *totals[-2:],
                heads[2],
                split[0],
                *split[-2:],
            ]
        )
    )
    return Passage(
        title, url, url, _ABS_HOST, stamp.isoformat(), "wayback", ABS_APPROVALS, text
    )


def approval_search(question, cutoff, saved, directory, http):
    """Try the end of the next month, then two days later. Never follow a redirect."""
    from http.client import HTTPException

    from scripts.disney_hulu_case import CaseError, read_saved_file
    from scripts.run_checkpoint import publish

    from .evidence import day, digest

    rows, proofs, failures = [], [], {}
    for period in approval_periods(question):
        target = _approval_url(period)
        after = period.replace(
            day=monthrange(period.year, period.month)[1]
        ) + timedelta(days=1)
        if after > day(cutoff):
            continue
        end = after.replace(day=monthrange(after.year, after.month)[1])
        tried = set()
        for probe in [
            None,
            *dict.fromkeys(min(end + timedelta(days=d), day(cutoff)) for d in (0, 2)),
        ]:
            try:
                if probe is None:
                    choices = sorted(
                        u for u in saved if _approval_stamp(u, period, cutoff)
                    )
                else:
                    lead = "https://archive.org/wayback/available?" + urlencode(
                        {"url": target, "timestamp": probe.strftime("%Y%m%d235959")}
                    )
                    data = json.loads(http(lead, max_bytes=30000))
                    found = data.get("archived_snapshots", {}).get("closest", {})
                    stamp = found.get("timestamp", "")
                    edition = f"https://web.archive.org/web/{stamp}/{target}"
                    if (
                        found.get("available") is not True
                        or str(found.get("status")) != "200"
                        or found.get("url") not in (edition, "http:" + edition[6:])
                        or not _approval_stamp(edition, period, cutoff)
                    ):
                        continue
                    choices = [edition]
                for url in choices:
                    if url in tried:
                        continue
                    tried.add(url)
                    raw = saved.get(url)
                    if raw is None:
                        raw = http(
                            url.replace("/https:", "id_/https:", 1), max_bytes=3_000_000
                        )
                    row = approval_passage(raw, url, period, cutoff)
                    if not row:
                        continue
                    sha = digest(raw)
                    path = directory / f"abs-approvals-{sha}.html"
                    if not path.exists():
                        publish(path, raw)
                    if read_saved_file(path) != raw:
                        raise CaseError("Changed ABS approval original")
                    rows.append(row)
                    proofs.append([url, sha])
                    break
                else:
                    continue
                break
            except (
                OSError,
                HTTPException,
                ValueError,
                AttributeError,
                TypeError,
            ) as exc:
                if isinstance(exc, CaseError):
                    raise
                failures[target] = getattr(exc, "code", type(exc).__name__)
    return rows, {"source": ABS_APPROVALS, "originals": proofs, "failures": failures}


def verify_approvals(rows, health, directory, question, cutoff):
    from scripts.disney_hulu_case import CaseError, read_saved_file

    from .evidence import digest

    actual = [p for p in rows if p.locator == ABS_APPROVALS]
    proofs = [h for h in health if h.get("source") == ABS_APPROVALS]
    if not actual and not proofs:
        return
    if not directory or not question or len(proofs) != 1:
        raise CaseError("Missing ABS approval proof")
    expected, periods = [], set(approval_periods(question))
    for url, sha in proofs[0]["originals"]:
        period = next((p for p in periods if _approval_stamp(url, p, cutoff)), None)
        if not period or not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise CaseError("Invalid ABS approval edition")
        periods.remove(period)
        raw = read_saved_file(directory / f"abs-approvals-{sha}.html")
        if digest(raw) != sha or not (p := approval_passage(raw, url, period, cutoff)):
            raise CaseError("Changed ABS approval source")
        expected.append(p)
    if actual != expected:
        raise CaseError("Approval rows differ from the archived edition")


_ABS_STATS = "/statistics/labour/employment-and-unemployment/labour-force-australia/"
_ABS_NEWS = "/media-centre/media-releases/"
_ABS_ARCHIVE = re.compile(
    r"https://web\.archive\.org/web/(\d{14})(id_)?/https://www\.abs\.gov\.au"
    r"(/[a-z0-9/-]+)"
)
_ABS_METRICS = (
    "unemployment rate",
    "participation rate",
    "employment",
    "employment to population ratio",
    "underemployment rate",
    "monthly hours worked",
    "full-time employment",
    "part-time employment",
)
_ABS_READING = re.compile(
    r"("
    + "|".join(_ABS_METRICS)
    + r") (?:remained at|increased (?:by|to)|decreased (?:by|to)|rose (?:by|to)|fell (?:by|to)) "
    r"\d[\d,.]*(?:%| million)?(?: to [\d,]+ people)?\."
)


def _abs_period(question):
    history = question.partition("?")[0]
    if not re.search(
        r"\b(?:Australia(?:n)?|(?-i:ABS))\b", question, re.IGNORECASE
    ) or not re.search(
        r"\b(?:jobs?|employment|unemployment|underemployment|labour force|participation)\b",
        question,
        re.IGNORECASE,
    ):
        return None
    dates = re.findall(rf"\b({_MONTH} 20\d\d)\b", history, re.IGNORECASE)
    return datetime.strptime(dates[0], "%B %Y").date() if len(dates) == 1 else None


def _abs_edition(url, period, cutoff, *, raw=False):
    m = _ABS_ARCHIVE.fullmatch(url)
    if not period or not m or bool(m[2]) != raw:
        return None
    try:
        captured = datetime.strptime(m[1], "%Y%m%d%H%M%S").date()
    except ValueError:
        return None
    release_month = period.replace(
        day=monthrange(period.year, period.month)[1]
    ) + timedelta(days=1)
    if captured.isoformat() > cutoff or captured.replace(day=1) != release_month:
        return None
    if m[3] == _ABS_STATS + period.strftime("%b-%Y").lower():
        return "statistics", captured.isoformat()
    if m[3].startswith(_ABS_NEWS):
        slug = m[3][len(_ABS_NEWS) :]
        if (
            re.fullmatch(r"[a-z0-9-]+", slug)
            and period.strftime("%B").lower() in slug.split("-")
            and {"employment", "unemployment", "labour"} & set(slug.split("-"))
        ):
            return "news", captured.isoformat()
    return None


def remember_abs_capture(saved, url, raw, question, cutoff):
    """Keep only already-fetched, relevant archive responses until their proofs arrive."""
    if _ABS_HOST not in url or len(raw) > 3_000_000 or len(saved) >= 4:
        return
    if _abs_edition(url, _abs_period(question), cutoff, raw=True) or (
        "id_/https:" in url
        and any(
            _approval_stamp(url.replace("id_/https:", "/https:", 1), p, cutoff)
            for p in approval_periods(question)
        )
    ):
        saved[url.replace("id_/https:", "/https:", 1)] = raw


def _abs_sections(blocks, period):
    """Keep the published national headings with their own consecutive observations."""
    for basis in ("seasonally adjusted", "trend"):
        heading = f"In {basis} terms, in {period:%B %Y}:"
        sections = []
        for start, label in enumerate(blocks, 1):
            if label != heading:
                continue
            rows = {}
            for block in blocks[start : start + len(_ABS_METRICS) + 1]:
                m = _ABS_READING.fullmatch(block)
                if not m:
                    break
                if m[1] in rows:
                    rows.clear()
                    break
                rows[m[1]] = block
            if {"unemployment rate", "participation rate", "employment"} <= rows.keys():
                sections.append(" ".join([heading, *rows.values()]))
        if len(sections) == 1:
            yield sections[0]


def _abs_news(text, period):
    """Match body observations only. Generic announcements do not establish a rate."""
    month = period.strftime("%B")
    first = re.split(r"(?<=[.?!])\s+", text)[0]
    if any(
        token != period.strftime("%B %Y")
        for token in re.findall(rf"\b{_MONTH} 20\d\d\b", first)
    ):
        return None
    prior = (period - timedelta(days=1)).strftime("%B")
    patterns = (
        rf"\bseasonally adjusted underemployment rate\b.{{0,55}}\d.{{0,60}} in {month} {period.year}\b",
        rf"\b(?:employment and unemployment|participation rate) in {month}\b.*?participation rate .{{0,65}}\d",
        r"\bemployment (?:rising|growing|increasing|falling|decreasing) by .{0,30}\d.*?unemployed .{0,40}\d",
        rf"\bseasonally adjusted monthly hours worked .{{0,50}}between {prior} and {month}\b",
        rf"\bseasonally adjusted unemployment rate .{{0,80}}\d.{{0,30}}in {month}\b",
    )
    if len(text) <= 400:
        return next(
            (
                i
                for i, pattern in enumerate(patterns)
                if re.search(pattern, text, re.IGNORECASE)
            ),
            None,
        )
    return None


def _abs_title(role, title, period):
    if role == "statistics":
        return (
            title
            == f"Labour Force, Australia, {period:%B %Y} | Australian Bureau of Statistics"
        )
    return (
        title.endswith(" | Australian Bureau of Statistics")
        and re.search(rf"\b{period:%B}\b", title)
        and not re.search(rf"\b(?!{period.year}\b)20\d\d\b", title)
    )


def _abs_article(raw):
    """Preserve a repeated line when both statistical bases print the same number."""
    from scripts.temporal_web import Article

    class OrderedArticle(Article):
        def close_block(self):
            previous, self.texts = self.texts, []
            super().close_block()
            previous.extend(self.texts)
            self.texts = previous

    parser = OrderedArticle()
    parser.feed(raw.decode("utf-8", errors="replace"))
    parser.close_block()
    return parser.title, parser.texts


def abs_release_context(archive, saved, result, question, cutoff):
    """Extract the two short sections from the same authenticated Wayback originals."""
    period = _abs_period(question)
    if not period or result["request"]["max_date"] != cutoff:
        return []
    from hashlib import sha256

    from scripts.focused_archive import anchored, check_source

    from .evidence import archived_passages

    extra, seen = [], set()
    for item in result["sources"]:
        if item["kind"] != "wayback":
            continue
        url = item["url"].partition("#:~:text=")[0]
        matched = _abs_edition(url, period, cutoff)
        if not matched or url in seen:
            continue
        row = check_source(item, cutoff)
        digest = row["proof"]["original_sha256"]
        blocks = getattr(archive, "originals", {}).get((url, digest), ())
        if raw := saved.get(url):
            if raw.startswith(b"%PDF") or sha256(raw).hexdigest() != digest:
                continue
            title, blocks = _abs_article(raw)
            if title != row["title"]:
                continue
        seen.add(url)
        if not blocks or not _abs_title(matched[0], row["title"], period):
            continue
        if matched[0] == "statistics":
            parts = list(_abs_sections(blocks, period))
        elif any(f"{period:%B %Y}" in b for b in blocks):
            parts = [b for b in blocks if _abs_news(b, period) is not None][:5]
        else:
            continue
        base = {
            **row,
            "url": url,
            "proof": {k: v for k, v in row["proof"].items() if k != "passage_sha256"},
        }
        extra.extend(anchored(base, text) for text in parts if len(text) <= 800)
    return archived_passages({"request": result["request"], "sources": extra}, cutoff)


def _abs_context(candidates, question, cutoff, seen, chars):
    """Keep both bases plus the monthly labour-force bridge, even after reranking."""
    period = _abs_period(question)
    if not period:
        return
    groups, dated = {}, set()
    for p in candidates:
        matched = _abs_edition(p.edition, period, cutoff)
        if not matched or (
            p.kind != "wayback"
            or p.publisher != _ABS_HOST
            or p.url.partition("#:~:text=")[0] != p.edition
            or p.available != matched[1]
            or not _abs_title(matched[0], p.title, period)
        ):
            continue
        if f"{period:%B %Y}" in p.text:
            dated.add(p.edition)
        if matched[0] == "statistics":
            if p.text.startswith(f"In seasonally adjusted terms, in {period:%B %Y}: "):
                rank = 0
            elif p.text.startswith(f"In trend terms, in {period:%B %Y}: "):
                rank = 1
            else:
                continue
        else:
            role = _abs_news(p.text, period)
            if role is None:
                continue
            rank = 2 + role
        key = (rank, p.edition, p.text)
        if key not in groups or p.url < groups[key].url:
            groups[key] = p
    # The earliest dated capture with a body observation wins, not the longest page.
    used = set()
    for (rank, _, _), p in sorted(groups.items()):
        if rank in used or p.edition not in dated:
            continue
        used.add(rank)
        if len(p.text) > chars or any(
            old.edition == p.edition and p.text in old.text for old in seen
        ):
            continue
        chars -= len(p.text)
        yield p


def macro_context(candidates, question, cutoff, initial, chars):
    """Select distinct clauses from verified editions for the requested series."""
    specs = {
        CENSUS: (
            r"authorized by building permits.{0,145}percent",
            r"housing starts (?:in \w+ were|rose|fell|increased|decreased).{0,150}percent",
            r"single.{1,3}family (?:housing starts|authorizations)",
            r"(?:five|5) units or more",
        ),
        BANK: (
            r"weekly earnings|regular pay|wage growth",
            r"services (?:CPI )?(?:price )?inflation",
            r"voted by|voted unanimously",
        ),
        LABOUR: (
            r"months? combined|revised down|revised up",
            r"average hourly earnings.{0,135}\b(?:rose|edged|increased|decreased|fell|changed|unchanged)\b.{0,90}\d",
            r"total nonfarm payroll employment",
            r"household survey|unemployment rate",
            r"employment in (?:government|health care)",
        ),
    }
    seen = list(initial.values())
    for p in employment_cost_tables(candidates, question, cutoff):
        if p not in seen and len(p.text) <= chars:
            chars -= len(p.text)
            seen.append(p)
            yield p
    if ref := labour_tables.period(question):
        for p in labour_tables.extract(candidates, ref, cutoff):
            if p not in seen and len(p.text) <= chars:
                chars -= len(p.text)
                seen.append(p)
                yield p
    if ppi_period(question, cutoff):
        for p in ppi_passages(candidates, question, cutoff):
            if p not in seen and len(p.text) <= chars:
                chars -= len(p.text)
                seen.append(p)
                yield p
    for period in approval_periods(question):
        for p in candidates:
            if (
                p.locator == ABS_APPROVALS
                and p.kind == "wayback"
                and p.publisher == _ABS_HOST
                and p.url == p.edition
                and (stamp := _approval_stamp(p.url, period, cutoff))
                and p.available == stamp.isoformat()
            ):
                if p not in seen and len(p.text) <= chars:
                    chars -= len(p.text)
                    seen.append(p)
                    yield p
                break
    for p in _snb_context(candidates, question, cutoff, seen, min(chars, 3000)):
        chars -= len(p.text)
        seen.append(p)
        yield p
    for p in _ons_context(candidates, question, cutoff, seen, min(chars, 2200)):
        chars -= len(p.text)
        seen.append(p)
        yield p
    for p in _abs_context(candidates, question, cutoff, seen, min(chars, 2000)):
        chars -= len(p.text)
        seen.append(p)
        yield p
    if wants_projections(question):
        for p in _projection_context(candidates, question, cutoff, seen, chars):
            chars -= len(p.text)
            yield p
    if CPI_QUERY.search(question):
        periods = cpi_rollover(question, cutoff)
        if periods:
            rows = _unadjusted_paragraphs(candidates, cutoff, periods)
            needed = [p for p in rows.values() if p not in seen]
            if sum(len(p.text) for p in needed) <= chars:
                for p in needed:
                    chars -= len(p.text)
                    seen.append(p)
                    yield p
        for p in _cpi_context(candidates, question, cutoff, seen, chars):
            chars -= len(p.text)
            yield p
    for host, patterns in specs.items():
        if not any(
            name == host and path not in {CPI_PATH, PPI_PATH}
            for name, path in routes(question)
        ):
            continue
        eligible = [
            p
            for p in candidates
            if p.kind == "publisher_pdf"
            and p.available <= cutoff
            and urlsplit(p.edition).hostname == host
            and not urlsplit(p.edition).path.startswith(CPI_PATH)
            and macro_lead(p.edition, cutoff)
        ]
        if not eligible:
            continue
        if host == CENSUS:
            months = construction_months(
                question, datetime.fromisoformat(cutoff).date()
            )
            eligible = [
                p
                for p in eligible
                if macro_lead(p.edition, cutoff) in months and p.locator == "p. 1"
            ]
            if not eligible:
                continue
        latest = max(p.available for p in eligible)
        for pattern in patterns:

            def relevant(p, pattern=pattern, latest=latest, host=host):
                return (
                    p.available == latest
                    and urlsplit(p.edition).hostname == host
                    and re.search(pattern, p.text, re.IGNORECASE)
                )

            if any(relevant(p) for p in seen):
                continue
            for p in eligible:
                if relevant(p) and len(p.text) <= chars and p not in seen:
                    seen.append(p)
                    chars -= len(p.text)
                    yield p
                    break
