"""Locate point-in-time Canadian Labour Force Survey releases by their actual cover."""

import re
from datetime import date, timedelta

from .statcan_accounts import HOST
from .statcan_cpi import MONTHS, PERIOD


def relevant(question):
    return bool(
        re.search(r"\bcanad(?:a|ian)\b", question, re.IGNORECASE)
        and re.search(
            r"\b(?:jobs?|unemployment|employment|labour|labor|hiring|workforce)\b",
            question,
            re.IGNORECASE,
        )
    )


def release_groups(question, cutoff):
    if not relevant(question):
        return []
    periods = [
        date(int(y), MONTHS[m.lower()], 1)
        for m, y in re.findall(PERIOD, question, re.IGNORECASE)
    ]
    prior = (cutoff.replace(day=1) - timedelta(days=1)).replace(day=1)
    if not periods:
        periods = [prior, (prior - timedelta(days=1)).replace(day=1)]
    groups = []
    for month in list(dict.fromkeys(periods))[:2]:
        if month >= cutoff or (cutoff - month).days > 740:
            continue
        start = (month + timedelta(days=32)).replace(day=1)
        first = start + timedelta(days=(4 - start.weekday()) % 7)
        # Candidates are dates to investigate. Neither a Friday nor the URL
        # establishes that the document is a labour survey for this month.
        dates = (first, first + timedelta(days=7), first - timedelta(days=1))
        urls = [
            f"{HOST}/{d:%y%m%d}/dq{d:%y%m%d}a-eng.pdf"
            for d in dates
            if start <= d <= cutoff
        ]
        if urls:
            groups.append(((month.year, month.month), urls))
    return groups


def cover_period(pages):
    for p in pages:
        if (
            p.kind != "publisher_pdf"
            or p.publisher != "Statistics Canada"
            or p.locator != "p. 1"
        ):
            continue
        for text in (*p.page_views[:1], p.text):
            found = re.match(
                r"^Labour\s*Force\s*Survey,\s*" + PERIOD, text, re.IGNORECASE
            )
            if found:
                return int(found[2]), MONTHS[found[1].lower()]
    return None


def cover_evidence(candidates, end, question):
    """Reserve the headline, including the actual month, before secondary commentary."""
    target = {d: set(urls) for d, urls in release_groups(question, end)}
    seen = set()
    for p in sorted(
        candidates,
        key=lambda s: (s.available, s.edition, s.locator, s.text),
        reverse=True,
    ):
        if p.locator != "p. 1" or p.available > end.isoformat() or p.edition in seen:
            continue
        period = cover_period([p])
        if p.edition not in target.get(period, ()) or not re.search(
            r"\bunemployment rate\b.{0,50}\d(?:\.\d)?\s*%", p.text, re.IGNORECASE
        ):
            continue
        seen.add(p.edition)
        yield p
