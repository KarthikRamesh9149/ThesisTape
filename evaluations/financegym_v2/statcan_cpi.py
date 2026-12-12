"""Look up a specific monthly Canadian CPI vintage and verify the reference period."""

import re
from calendar import month_name
from datetime import date, timedelta

from .statcan_accounts import HOST

MONTHS = {s.lower(): i for i, s in enumerate(month_name) if i}
PERIOD = r"(" + "|".join(MONTHS) + r")\s*,?\s*(20\d{2})\b"


def relevant(question):
    return bool(
        re.search(r"\bcanad(?:a|ian)\b", question, re.IGNORECASE)
        and re.search(
            r"\b(?:consumer prices?|inflation|CPI)\b", question, re.IGNORECASE
        )
    )


def release_groups(question, cutoff):
    """Dates are discovery guesses only. A different print never substitutes for an explicit month."""
    if not relevant(question):
        return []
    explicit = [
        date(int(year), MONTHS[m.lower()], 1)
        for m, year in re.findall(PERIOD, question, re.IGNORECASE)
    ]
    last = (cutoff.replace(day=1) - timedelta(days=1)).replace(day=1)
    periods = explicit or [last, (last - timedelta(days=1)).replace(day=1)]
    groups = []
    for period in list(dict.fromkeys(periods))[:2]:
        if period >= cutoff or (cutoff - period).days > 740:
            continue
        month = (period + timedelta(days=32)).replace(day=1)
        first = month + timedelta(days=(1 - month.weekday()) % 7)
        dates = [first + timedelta(days=offset) for offset in (14, 21, 7, 15, 13)]
        urls = [
            f"{HOST}/{d:%y%m%d}/dq{d:%y%m%d}a-eng.pdf" for d in dates if d <= cutoff
        ]
        if urls:
            groups.append(((period.year, period.month), urls))
    return groups


def cover_period(pages):
    for p in pages:
        if p.kind != "publisher_pdf" or p.locator != "p. 1":
            continue
        for text in (*p.page_views[:1], p.text):
            if match := re.match(
                r"^Consumer\s*Price\s*Index,\s*" + PERIOD, text, re.IGNORECASE
            ):
                return int(match[2]), MONTHS[match[1].lower()]
    return None


def selected(candidates, initial, question, cutoff, budget):
    """Read the headline and full comparison header through the last requested component."""
    from dataclasses import replace

    if not relevant(question):
        return []
    urls = {
        url: period
        for period, leads in release_groups(question, cutoff)
        for url in leads
    }
    eligible = {
        p.edition
        for p in candidates
        if p.kind == "publisher_pdf"
        and p.edition in urls
        and p.available <= cutoff.isoformat()
        and cover_period([p]) == urls[p.edition]
    }
    picked = []
    for edition in sorted(eligible, reverse=True):
        pages = {
            p.locator: p
            for p in candidates
            if p.kind == "publisher_pdf"
            and p.edition == edition
            and p.available <= cutoff.isoformat()
            and p.page_views
        }
        for page, p in pages.items():
            text = p.page_views[0]
            if page == "p. 1":
                portion = text[:860].rsplit(" ", 1)[0] if len(text) > 860 else text
                portion = re.split(r"\s+Chart\s+[1-9]\b", portion)[0]
            elif re.search(
                r"Consumer Price Index, major components and special aggregates,? Canada.{0,8}Not seasonally adjusted",
                text[:340],
                re.IGNORECASE,
            ):
                matches = [
                    m.end()
                    for m in re.finditer(
                        r"(?:Shelter|Energy|Food|Transportation|Gasoline)\d*(?:\s+[-\d.]+){6}\b",
                        text,
                    )
                    if re.search(
                        r"\b" + re.match(r"[A-Za-z]+", m[0])[0] + r"\b",
                        question,
                        re.IGNORECASE,
                    )
                ]
                if not matches:
                    continue
                portion = text[: max(matches)]
            else:
                continue
            if len(portion) > min(budget, 1600) or any(
                v.edition == edition and portion in v.text for v in initial.values()
            ):
                continue
            picked.append(replace(p, text=portion))
            budget -= len(portion)
    return picked
