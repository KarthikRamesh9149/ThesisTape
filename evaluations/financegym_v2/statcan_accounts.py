"""Find Statistics Canada's dated quarterly expenditure accounts and select their discussion of demand."""

import re
from calendar import monthrange
from dataclasses import replace
from datetime import date, timedelta

from . import release_tables

HOST = "https://www150.statcan.gc.ca/n1/daily-quotidien"
ORDINALS = ("first", "second", "third", "fourth")
COVER = re.compile(
    r"^Gross domestic product,\s*income and expenditure,?\s*"
    r"(first|second|third|fourth) quarter\s+(20\d\d)\b",
    re.IGNORECASE,
)
DEMAND = re.compile(r"\bfinal domestic demand\b", re.IGNORECASE)
CHANGE = re.compile(
    r"\b(?:did not|was|were|grew|rose|fell|declin\w*|increas\w*|decreas\w*|"
    r"remain\w*|chang\w*|edged|expand\w*|contract\w*|rebound\w*|flat)\b",
    re.IGNORECASE,
)


def relevant(question):
    return bool(
        re.search(r"\bcanad(?:a|ian)\b", question, re.IGNORECASE)
        and re.search(
            r"\b(?:domestic demand|expenditure.based GDP|GDP by expenditure|"
            r"gross domestic product,? income and expenditure|quarterly national accounts)\b",
            question,
            re.IGNORECASE,
        )
    )


def release_groups(question, cutoff):
    """The last weekdays in Feb/May/Aug/Nov are discovery leads, never publication evidence."""
    dated = {}
    for year in range(cutoff.year - 1, cutoff.year + 1):
        for month, quarter in ((2, 4), (5, 1), (8, 2), (11, 3)):
            end = date(year, month, monthrange(year, month)[1])
            days = [end - timedelta(days=n) for n in range(7)]
            last = [d for d in days if d.weekday() < 5][:3]
            if last[-1] <= cutoff:
                dated[(year - int(month == 2), quarter)] = last
    recent = list(dated)[::-1]
    if not recent:
        return []
    periods = [recent[0]]
    if cutoff < dated[recent[0]][0] and len(recent) > 1:
        periods.append(recent[1])
    for q, year in re.findall(r"\bQ([1-4])\s+(20\d\d)\b", question, re.IGNORECASE):
        period = (int(year), int(q))
        if period in dated and period not in periods:
            periods.append(period)
            break
    return [
        (
            period,
            [
                f"{HOST}/{d:%y%m%d}/dq{d:%y%m%d}{letter}-eng.pdf"
                for d in dated[period]
                if d <= cutoff
                for letter in ("a", "b")
            ],
        )
        for period in periods
    ]


def cover_period(passages):
    for p in passages:
        if p.kind != "publisher_pdf" or p.locator != "p. 1":
            continue
        for text in (*p.page_views[:1], p.text):
            if match := COVER.match(text):
                return int(match[2]), ORDINALS.index(match[1].lower()) + 1
    return None


def demand_tables(layout):
    """Keep the original column alignment of real quarterly changes and dollar levels."""
    lines = [s.replace("\xa0", " ").rstrip() for s in layout.splitlines() if s.strip()]
    starts = [i for i, line in enumerate(lines) if release_tables.TITLE.match(line)]
    for start, end in zip(starts, [*starts[1:], len(lines)]):
        block = lines[start:end]
        first = next(
            (i for i, s in enumerate(block) if release_tables.ROW.fullmatch(s.strip())),
            None,
        )
        if first is None:
            continue
        header = " ".join(" ".join(s.split()) for s in block[:first]).lower()
        if not (
            re.search(
                r"real gross domestic product by expenditure account[ ,–-]+quarterly change",
                header,
            )
            and "quarter-to-quarter % change" in header
            and "millions of dollars" in header
            and re.search(r"\b20\d\d\b", header)
        ):
            continue
        rows = [
            s
            for s in block[first:]
            if re.match(
                r"^\s*(?:gross domestic product at market prices|final domestic demand)\s+[-+\d]",
                s,
                re.IGNORECASE,
            )
            and release_tables.ROW.fullmatch(s.strip())
        ]
        if any(s.strip().lower().startswith("final domestic demand ") for s in rows):
            yield "\n".join([*block[:first], *rows])


def search_passages(pages):
    """Reserve generic search space for other series in a multi-part economic question."""
    cover = next(
        p
        for p in pages
        if p.kind == "publisher_pdf"
        and p.locator == "p. 1"
        and any(COVER.match(t) for t in (p.text, *p.page_views[:1]))
    )
    return [
        cover,
        *(
            p
            for p in pages
            if p.kind == release_tables.TABLE_KIND
            and next(demand_tables(p.text), None) == p.text
        ),
    ]


def selected(passages, question, cutoff, budget):
    if not relevant(question):
        return []
    # Publication dates come from the version-checked PDF reader. An unrelated
    # edition that happens to mention the series is not evidence from the accounts.
    urls = {
        u: period for period, leads in release_groups(question, cutoff) for u in leads
    }
    editions = {}
    for p in passages:
        page = re.fullmatch(r"p\. ([1-9]\d*)", p.locator)
        if (
            p.edition in urls
            and p.kind in {"publisher_pdf", release_tables.TABLE_KIND}
            and p.publisher == "Statistics Canada"
            and p.available <= cutoff.isoformat()
            and page
            and p.url == f"{p.edition}#page={page[1]}"
        ):
            editions.setdefault(p.edition, []).append(p)
    result = []
    for url, group in sorted(
        editions.items(), key=lambda x: x[1][0].available, reverse=True
    ):
        if cover_period(group) != urls[url]:
            continue
        for p in group:
            if p.locator != "p. 1" or p.kind != "publisher_pdf":
                continue
            text = p.page_views[0] if p.page_views else p.text
            for match in DEMAND.finditer(text):
                prior = text.rfind(". ", 0, match.start())
                start = (
                    prior + 2
                    if prior >= 0 and match.start() - prior <= 160
                    else match.start()
                )
                end = re.search(r"[.!?](?=\s|$)", text[match.end() : match.end() + 400])
                if end is None:
                    continue
                after = text[match.end() : match.end() + end.start()]
                if re.search(
                    r"\b(?:chart|table|quarterly change)\b", after, re.IGNORECASE
                ) or not CHANGE.search(after):
                    continue
                sentence = text[start : match.end() + end.end()]
                if len(sentence) <= budget:
                    result.append(replace(p, text=sentence))
                    budget -= len(sentence)
                    break
            else:
                continue
            break
        for p in group:
            if (
                p.kind == release_tables.TABLE_KIND
                and len(p.text) <= budget
                and next(demand_tables(p.text), None) == p.text
            ):
                result.append(replace(p, kind="publisher_pdf"))
                budget -= len(p.text)
                break
    return result
