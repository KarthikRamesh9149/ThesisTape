"""Public FOMC statement discovery and compact, source-verbatim policy histories."""

import re
from dataclasses import replace
from datetime import timedelta
from urllib.parse import urlsplit

from .evidence import day

HOST = "www.federalreserve.gov"
CALENDAR = f"https://{HOST}/monetarypolicy/fomccalendars.htm"
HISTORY = f"https://{HOST}/monetarypolicy/fomchistorical{{year}}.htm"
PATH = re.compile(r"/monetarypolicy/files/monetary(20\d{6})a1\.pdf")
LINK = re.compile(
    rb"""(?:/newsevents/pressreleases/|/monetarypolicy/files/monetary|/newsevents/press/monetary/)(?:monetary)?(20\d{6})a(?:\.htm|1\.pdf)["']""",
    re.IGNORECASE,
)
DECISION = re.compile(
    r"\b(?:Committee|FOMC) (?:decided|voted|agreed) to (raise|lower|maintain|keep|reduce|increase) the target range\b",
    re.IGNORECASE,
)


def relevant(question):
    return bool(
        re.search(
            r"\b(?:federal reserve|federal funds|fomc|fed)\b", question, re.IGNORECASE
        )
        and re.search(
            r"change|basis point|increase|decrease|how (?:large|much)|next|coming|upcoming|outlook|expect"
            r"|\b(?:rate cuts?|rate hikes?|cut (?:in )?(?:interest )?rates?|hold rates?)\b",
            question,
            re.IGNORECASE,
        )
    )


def statement_url(d):
    return f"https://{HOST}/monetarypolicy/files/monetary{d:%Y%m%d}a1.pdf"


def calendar_days(raw, cutoff):
    return sorted(
        {
            d
            for stamp in LINK.findall(raw)
            if (
                d := day(
                    f"{stamp[:4].decode()}-{stamp[4:6].decode()}-{stamp[6:].decode()}"
                )
            )
            <= cutoff
        }
    )


def period_dates(fetch, current):
    # The calendar supplies past document identifiers only. Neither raw calendar text nor later links leave this function.
    start = current - timedelta(days=390)
    seen = set(calendar_days(fetch(CALENDAR), current))
    for year in range(current.year, start.year - 1, -1):
        if (
            not any(d.year == year for d in seen)
            and len([d for d in seen if start <= d < current]) < 7
        ):
            seen.update(calendar_days(fetch(HISTORY.format(year=year)), current))
    return sorted((d for d in seen if start <= d < current), reverse=True)[:7]


def edition_day(p, cutoff):
    ptr = urlsplit(p.edition)
    valid = PATH.fullmatch(ptr.path)
    if (
        p.kind != "publisher_pdf"
        or ptr.scheme != "https"
        or ptr.netloc != HOST
        or ptr.query
        or ptr.fragment
        or not valid
        or p.available.replace("-", "") != valid[1]
    ):
        return None
    d = day(p.available)
    return d if d <= cutoff else None


def excerpts(passages, cutoff):
    """One exact decision sentence per immediately preceding statement, preserving its original PDF page."""
    groups = {}
    for p in passages:
        d = edition_day(p, cutoff)
        if d is None or (cutoff - d).days > 450:
            continue
        m = DECISION.search(p.text)
        if not m:
            continue
        rest = p.text[m.start() :]
        sentence = re.split(
            r"(?<=[a-z%])\.\s|(?<=percent)\.(?=$)",
            rest,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0].rstrip(".")
        if (
            re.search(r"\bpercent\b|\d\s*%", sentence, re.IGNORECASE)
            and 35 <= len(sentence) <= 360
        ):
            old = groups.get(d)
            if old is None or (p.locator, sentence) < (old.locator, old.text):
                groups[d] = replace(p, text=sentence)
    return [groups[d] for d in sorted(groups, reverse=True)[:8]]
