"""Original release months and seasonally adjusted US openings, hires and quits."""

import re
from calendar import month_name
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal

PATH = "/news.release/archives/jolts_"
ROOT = "https://www.bls.gov" + PATH
TOPIC = r"\b(?:JOLTS|job openings and labo[u]?r turnover)\b"
MONTH = r"(?:" + "|".join(month_name[1:]) + r")"
LABELS = {"1": "Job openings", "2": "Hires", "4": "Quits"}


def period(question):
    ask = question.partition("?")[0]
    if not re.search(TOPIC, ask, re.IGNORECASE):
        return None
    dates = set(re.findall(rf"\b{MONTH} 20\d\d\b", ask, re.IGNORECASE))
    return datetime.strptime(dates.pop(), "%B %Y").date() if len(dates) == 1 else None


def candidate_days(reference, end):
    # Typically in the last week of the following month or early in the next.
    # A path is only a discovery lead. Check the printed issue and header.
    first = (reference.replace(day=28) + timedelta(days=5)).replace(day=1)
    dates = [first + timedelta(days=k) for k in range(22, 39)]
    return sorted(
        (d for d in dates if d.weekday() < 5 and d <= end),
        key=lambda d: (d.weekday() not in (1, 2), abs((d - first).days - 30), d),
    )[:6]


def release(url, cutoff):
    m = re.fullmatch(re.escape(ROOT) + r"(\d{8})\.pdf", url)
    if not m:
        return None
    try:
        d = datetime.strptime(m[1], "%m%d%Y").date()
    except ValueError:
        return None
    return d if d.isoformat() <= cutoff else None


def headline(text, day):
    match = re.match(
        rf"For release 10:00 a\.m\. \(ET\) {day:%A}, {day:%B} {day.day}, {day:%Y} USDL-{day:%y}-\d{{4}} "
        rf"Technical information:.{{1,175}}?www\.bls\.gov/jlt .{{1,140}}?JOB OPENINGS AND LABOR TURNOVER [–—-] ({MONTH} 20\d\d) "
        r"T ?he number of job openings\b",
        text[:700],
        re.IGNORECASE,
    )
    if not match:
        return None
    ref = datetime.strptime(match[1], "%B %Y").date()
    return ref if 50 <= (day - ref).days <= 70 else None


def _previous(m):
    return (m - timedelta(days=1)).replace(day=1)


def _column(m):
    name = m.strftime("%B")
    return (
        name if len(name) <= 4 else name[: 4 if m.month == 9 else 3] + "."
    ) + f" {m.year}"


def row(text, ref):
    """Read the two latest level cells only after validating both header bands."""
    prev = _previous(ref)
    months = [
        ref.replace(year=ref.year - 1),
        _previous(_previous(prev)),
        _previous(prev),
        prev,
        ref,
    ]
    columns = (
        " ".join(map(_column, months))
        + f"p Change from: {_column(prev)} - {_column(ref)}p"
    )
    for number, title in LABELS.items():
        head = f"Table {number}. {title} levels and rates by industry and region, seasonally adjusted1 Industry and region Levels (in thousands) Rates2 {columns} {columns} Total"
        if not text.startswith(head):
            continue
        end = text.partition(" INDUSTRY")[0]
        match = re.fullmatch(
            r"(?:\. ){3,100}((?:\d{1,3}(?:,\d{3})* ){5})([-−]?\d[\d,]*) ((?:\d\.\d ){5})([-−]?\d\.\d)",
            end[len(head) :],
        )
        if not match:
            return None
        levels = [int(s.replace(",", "")) for s in match[1].split()]
        rates = list(map(Decimal, match[3].split()))
        if levels[-1] - levels[-2] != int(
            match[2].replace("−", "-").replace(",", "")
        ) or rates[-1] - rates[-2] != Decimal(match[4].replace("−", "-")):
            return None
        return number, end, levels[-2], levels[-1]
    return None


def extract(passages, reference, cutoff):
    summaries = {}
    for p in passages:
        pub = release(p.edition, cutoff)
        if (
            not pub
            or p.kind != "publisher_pdf"
            or p.available != pub.isoformat()
            or p.publisher != "Bureau of Labor Statistics"
            or not re.fullmatch(r"p\. [1-9]\d*", p.locator)
            or p.url != p.edition + "#page=" + p.locator[3:]
            or not p.page_views
            or not any(p.text in v for v in p.page_views)
        ):
            continue
        summaries.setdefault(p.edition, {}).setdefault(p.locator, p)
    if len(summaries) != 1:
        return ()
    pages = next(iter(summaries.values()))
    cover = pages.get("p. 1")
    if (
        not reference
        or not cover
        or headline(cover.page_views[0], release(cover.edition, cutoff)) != reference
    ):
        return ()
    found = {}
    for p in pages.values():
        reading = row(p.page_views[0], reference)
        if reading:
            key, line, *_ = reading
            if key in found:
                return ()
            found[key] = replace(p, text=line)
    return (cover, *(found[k] for k in sorted(found)))


def midpoint(question, cutoff, passages):
    """The target is defined by the question. Do not assume a later print."""
    ref = period(question)
    if (
        not ref
        or not re.search(
            r"\b(?:recover|reverse|regain|recoup) half (?:of )?the (?:drop|decline|loss|fall)\b",
            question,
            re.IGNORECASE,
        )
        or not re.search(
            r"\bseasonally adjusted total nonfarm", question, re.IGNORECASE
        )
        or re.search(
            r"\b(?:not seasonally adjusted|unadjusted|private sector)\b",
            question,
            re.IGNORECASE,
        )
        or not re.search(
            rf"\bfrom {_previous(ref):%B} to {ref:%B}\b", question, re.IGNORECASE
        )
        or not re.search(r"\bhow many (?:job )?openings\b", question, re.IGNORECASE)
    ):
        return {}
    found = {}
    for pid, p in passages.items():
        pub = release(p.get("edition", ""), cutoff)
        if (
            not pub
            or pub.isoformat() != p.get("available")
            or p.get("kind") != "publisher_pdf"
            or p.get("publisher") != "Bureau of Labor Statistics"
            or not 50 <= (pub - ref).days <= 70
        ):
            continue
        parsed = row(p["text"], ref)
        if not parsed or parsed[0] != "1":
            continue
        _, line, a, b = parsed
        if b >= a or len(line[line.index("Total") :]) > 240:
            return {}
        found[(p["edition"], a, b)] = (pid, line)
    if len(found) != 1:
        return {}
    (_, a, b), (pid, line) = next(iter(found.items()))
    return {
        "C19": {
            "operator": "mean",
            "label": "Halfway recovery in seasonally adjusted job openings from published levels",
            "value": str((a + b) * 500),
            "unit": "openings",
            "left": f"{pid}:{a:,}",
            "right": f"{pid}:{b:,}",
            "expression": f"({a:,} + {b:,}) × 1,000 ÷ 2",
            "evidence_ids": [pid],
            "signed_terms": [[pid, line[line.index("Total") :]]],
        }
    }
