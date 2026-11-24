"""Publisher discovery leads. Every search is bounded by the task date; evidence comes from the verified PDF."""

import json
import re
from calendar import monthrange
from datetime import datetime, timedelta
from urllib.parse import urlencode, urlsplit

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


def calendar_urls(host, query, end):
    """Bounded searches of public release series, including when search indexes return no links."""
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
