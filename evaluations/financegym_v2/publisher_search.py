"""Publisher discovery leads. Every search is bounded by the task date; evidence comes from the verified PDF."""

import json
import re
from calendar import monthrange
from datetime import datetime, timedelta
from urllib.parse import urlencode, urlsplit

BANK = "www.bankofengland.co.uk"
BANK_PATH = "/-/media/boe/files/monetary-policy-summary-and-minutes/"
LABOUR = "www.bls.gov"
JOBS_PATH = "/news.release/archives/empsit_"
CPI_PATH = "/news.release/archives/cpi_"
US = r"\b(?:(?-i:US)\b|U\.S\.|United States\b|BLS\b|Bureau of Labor Statistics\b)"
PRICES = r"\b(?:(?<!-)CPI\b(?!-W)|consumer price(?:s| index| inflation)?\b)"
CPI_QUERY = re.compile(
    rf"(?<!-)\bCPI-U\b|{US}.{{0,70}}{PRICES}|{PRICES}.{{0,70}}{US}", re.IGNORECASE
)
CENSUS = "www.census.gov"
CONSTRUCTION = "/construction/nrc/pdf/"
ISSUE = "newresconst_"

ROUTES = (
    (
        r"\bberkshire(?: hathaway)?\b|\bbrk[. -][ab]\b",
        "www.berkshirehathaway.com",
        "/news/",
    ),
    (r"\bnintendo\b", "www.nintendo.co.jp", "/ir/pdf/"),
    (
        r"\bfederal reserve\b|\bfomc\b|\bfederal open market\b",
        "www.federalreserve.gov",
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
    return [
        (host, path)
        for pattern, host, path in ROUTES
        if re.search(pattern, query, re.IGNORECASE)
    ]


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


def _cpi_urls(query, end):
    """Bounded discovery only. The printed header must confirm both dates."""
    days = []
    explicit = calendar_dates(query, end)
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
        if CPI_QUERY.search(query):
            return _cpi_urls(query, end)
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
    if host == "www.federalreserve.gov" and re.search(
        r"FOMC|policy rate|funds|rate decision|target range|monetary policy",
        query,
        re.IGNORECASE,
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
        days = [through - timedelta(days=i) for i in range((through - start).days + 1)]
        # Scheduled meetings usually end on Wednesday. Explicit dates and other recent
        # weekdays also cover off-cycle announcements. Only verified statements are admitted.
        sequence = dict.fromkeys(
            calendar_dates(query, end)
            + [d for d in days if d.weekday() == 2]
            + days[:7]
        )
        return [
            f"https://{host}/monetarypolicy/files/monetary{d:%Y%m%d}a1.pdf"
            for d in list(sequence)[:14]
        ]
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
    if host == LABOUR and CPI_QUERY.search(query):
        return any(
            urlsplit(p.edition).path.startswith(CPI_PATH)
            and p.locator == "p. 1"
            and _cpi_reference(p.edition, p.available, query)
            for p in passages
        )
    if host == "www.federalreserve.gov" and re.search(
        r"FOMC|target range|rate decision|policy rate|federal funds",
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


def _cpi_reference(url, available, question):
    """A CPI edition reports on the month before its verified publication day."""
    release = macro_lead(url, available)
    if not release or release.isoformat() != available:
        return None
    month = (release.replace(day=1) - timedelta(days=1)).replace(day=1)
    if month in _cpi_months(question, release):
        return month
    return None


def _cpi_headline(text, month):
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


def macro_edition(url, cutoff, lead, header):
    """Read actual release date, not the earlier MPC meeting or the payroll reference month."""
    host = urlsplit(url).hostname
    title = None
    if host == CENSUS:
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
        if (
            not pub
            or macro_lead(url, cutoff) != pub
            or not re.search(
                rf"embargoed until.{{1,95}}\b{pub:%B} {pub.day}, {pub:%Y}\b",
                header[:300],
                re.IGNORECASE,
            )
        ):
            return None
        if urlsplit(url).path.startswith(CPI_PATH):
            month = pub.replace(day=1) - timedelta(days=1)
            if not _cpi_headline(header[:850], month):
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
            and (month := _cpi_reference(p.edition, p.available, question))
        ):
            editions.setdefault((month, p.edition), []).append(p)
    for (month, url), pages in sorted(editions.items(), reverse=True):
        headline = next(
            (p for p in pages if p.locator == "p. 1" and _cpi_headline(p.text, month)),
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
    if CPI_QUERY.search(question):
        for p in _cpi_context(candidates, question, cutoff, seen, chars):
            chars -= len(p.text)
            yield p
    for host, patterns in specs.items():
        if not any(
            name == host and path != CPI_PATH for name, path in routes(question)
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
