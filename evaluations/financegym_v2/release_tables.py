"""Recover dated, labeled component rows from statistical release tables."""

import itertools
import re
from dataclasses import replace
from datetime import date
from typing import NamedTuple
from urllib.parse import urlsplit

from scripts.focused_archive import terms

TABLE_KIND = "publisher_table"
TITLE = re.compile(
    r"^\s*(?:Appendix\s+)?Table\s+(?:\d+[A-Za-z]?|[A-Z])\b", re.IGNORECASE
)
POINTS = re.compile(r"\bpercentage[ -]points?\b", re.IGNORECASE)
CONTRIBUTION = re.compile(r"\bcontribut\w*\b", re.IGNORECASE)
QUESTION = re.compile(
    r"\b(?:contribut\w*|percentage[ -]points?|drivers?|drove)\b", re.IGNORECASE
)
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
VALUE = r"(?:[+−–-]?\d[\d,]*(?:\.\d+)?%?|\([\d,]+(?:\.\d+)?\)|[—…])"
ROW = re.compile(rf"^(?:\d{{1,3}}\s+)?([A-Za-z].*?)\s+{VALUE}(?:\s+{VALUE})+\s*$")
SECTION = re.compile(
    r"^\s*(?:percentage points?|percent(?:age)? change)\b", re.IGNORECASE
)


# BEA releases print the real and current-dollar series under a single title.
# Never select a second occurrence of the same label from the nominal block.
REAL_TABLE = re.compile(
    r"Table 1\. Real Gross Domestic Product and Related Measures: Percent Change from Preceding Period",
    re.IGNORECASE,
)
CONTRIBUTIONS = re.compile(
    r"Table 2\. Contributions to Percent Change in Real Gross Domestic Product",
    re.IGNORECASE,
)
SALES = re.compile(r"\bfinal sales\b", re.IGNORECASE)
FINAL_LABEL = re.compile(
    r"Final sales (?:of domestic product|to (?:private )?domestic purchasers)",
    re.IGNORECASE,
)
PERCENT = "Percent Change from Preceding Period"
ANNUAL = "Seasonally adjusted at annual rates"
PP = "Percentage points at annual rates:"


def _source_lines(layout):
    return [" ".join(s.split()) for s in layout.splitlines() if s.strip()]


def _header(lines):
    # Some historical BEA editions print the right-hand line label directly
    # against the final year. Parse that one form without rewriting the quote.
    if len(lines) < 5:
        return None
    label = lines[2]
    stuck = re.fullmatch(r"(Line(?: 20\d{2}){2,}) Line(20\d{2})", label)
    if stuck and (REAL_TABLE.fullmatch(lines[0]) or CONTRIBUTIONS.fullmatch(lines[0])):
        label = f"{stuck[1]} {stuck[2]} Line"
    if not (
        lines[1] == ANNUAL
        and re.fullmatch(r"Line(?: 20\d{2}){2,} Line", label)
        and re.fullmatch(r"Q[1-4](?: Q[1-4])+", lines[3])
    ):
        return None
    years = list(map(int, YEAR.findall(label)))
    quarters = [int(v[1]) for v in lines[3].split()]
    if any(q != p % 4 + 1 for p, q in itertools.pairwise(quarters)):
        return None
    ny = 1 + quarters[1:].count(1)
    column_years = years[-ny:]
    if len(column_years) != ny or any(
        y != x + 1 for x, y in itertools.pairwise(column_years)
    ):
        return None
    return len(years) - ny + len(quarters), (years[-1], quarters[-1])


def _cells(line, count):
    parts = line.split()
    if len(parts) < count + 3 or not parts[0].isdigit() or parts[0] != parts[-1]:
        return None
    label = " ".join(parts[1 : -count - 1])
    values = parts[-count - 1 : -1]
    if not all(re.fullmatch(r"[-−+]?\d+\.\d+", s) for s in values):
        return None
    return label, values


def real_sales(layout):
    """Collect only the real final-sales measures in the original quarterly layout."""
    lines = _source_lines(layout)
    start = next((i for i, s in enumerate(lines) if REAL_TABLE.fullmatch(s)), None)
    if start is None:
        return None
    lines = lines[start:]
    header = _header(lines)
    if not header:
        return None
    rows = {}
    for i, line in enumerate(lines[4:], 4):
        if TITLE.match(line) or re.search(
            r"current[- ]dollar|nominal measures|chained dollars|billions of dollars",
            line,
            re.IGNORECASE,
        ):
            break
        if "final sales" not in line.lower():
            continue
        if (
            line.lower().endswith("private domestic")
            and i + 1 < len(lines)
            and lines[i + 1].startswith("purchasers ")
        ):
            line += " " + lines[i + 1]
        pair = _cells(line, header[0])
        if pair and FINAL_LABEL.fullmatch(pair[0]):
            if pair[0].lower() in rows:
                return None
            rows[pair[0].lower()] = line
    if rows:
        return "\n".join(lines[:4] + list(rows.values()))
    return None


def _bea(edition, url, locator):
    return bool(
        re.fullmatch(
            r"https://www\.bea\.gov/sites/default/files/20\d{2}-\d{2}/gdp[1-4]q\d\d[-_](?:adv|2nd|3rd)\.pdf",
            edition,
        )
        and re.fullmatch(r"p\. [1-9]\d*", locator)
        and url == edition + "#page=" + locator[3:]
    )


def _aligned(edition, lines):
    header = _header(lines)
    if not header:
        return False
    y, q = header[1]
    return bool(re.search(rf"/gdp{q}q{y % 100:02d}[-_]", edition))


def final_sales_rows(passages, editions, question, cutoff, chars):
    if not SALES.search(question):
        return []
    periods = {
        (int(y), int(q))
        for q, y in re.findall(r"\bQ([1-4]) (20\d\d)\b", question, re.IGNORECASE)
    }
    for ordinal, year in re.findall(
        r"\b(first|second|third|fourth)[ -]quarter (?:of )?(20\d\d)\b", question.lower()
    ):
        periods.add(
            (int(year), ("first", "second", "third", "fourth").index(ordinal) + 1)
        )
    for edition in editions:
        for p in passages:
            if (
                p.kind != TABLE_KIND
                or p.edition != edition
                or len(p.text) > chars
                or date.fromisoformat(p.available) > cutoff
                or not _bea(p.edition, p.url, p.locator)
            ):
                continue
            lines = _source_lines(p.text)
            if (
                not lines
                or not REAL_TABLE.fullmatch(lines[0])
                or not _aligned(edition, lines)
            ):
                continue
            if periods and _header(lines)[1] not in periods:
                continue
            if real_sales(p.text) == p.text:
                return [replace(p, kind="publisher_pdf")]
    return []


def bea_basis(p, literal, quotes=None, display=""):
    """Prove the scale of a decimal cell, using the row and table on one authenticated page."""
    edition = p.get("edition") or ""
    if p.get("kind") != "publisher_pdf" or not _bea(
        edition, p.get("url"), p.get("locator") or ""
    ):
        return None
    lines = _source_lines(p["text"])
    if not _aligned(edition, lines):
        return None
    if REAL_TABLE.fullmatch(lines[0]) and real_sales(p["text"]) == p["text"]:
        title = PERCENT
        rows = lines[4:]
    elif CONTRIBUTIONS.fullmatch(lines[0]) and lines[4] == PP:
        title = PP
        rows = lines[5:]
    else:
        return None
    count = _header(lines)[0]
    if not rows or not re.fullmatch(r"[-−+]?\d+\.\d+", literal):
        return None
    matches = []
    while rows:
        line, *rows = rows
        pair = _cells(line, count)
        if (
            not pair
            and rows
            and re.fullmatch(r"\d+ (?:Less: )?[A-Za-z ,()-]+", line)
            and rows[0][0].islower()
        ):
            line += " " + rows.pop(0)
            pair = _cells(line, count)
        if not pair or re.search(r"%|\bdollars?\b|(?<!Less):", pair[0], re.IGNORECASE):
            return None
        label, values = pair
        if literal not in values:
            continue
        if quotes is not None and not any(line in " ".join(q.split()) for q in quotes):
            continue
        if title == PERCENT and display:
            anchors = {m[0].lower() for m in FINAL_LABEL.finditer(display)}
            if anchors and label.lower() not in anchors:
                continue
        matches.append(line)
    return title if len(matches) == 1 else None


class RowMatch(NamedTuple):
    topics: set
    label_size: int
    position: int
    scope: tuple
    lines: tuple


def _row_label(line):
    match = ROW.fullmatch(line.strip())
    if match and match[1].strip().casefold() not in {"line", "year", "quarter"}:
        return match[1].strip()
    return None


def table_sections(layout):
    """Keep the layout of actual contribution tables. Adjacent tables never share headers."""
    lines = [
        line.expandtabs().replace("\xa0", " ").rstrip()
        for line in layout.splitlines()
        if line.strip()
    ]
    starts = [i for i, line in enumerate(lines) if TITLE.match(line)]
    for start, end in zip(starts, [*starts[1:], len(lines)]):
        section = lines[start:end]
        first = next((i for i, line in enumerate(section) if _row_label(line)), None)
        if first is None:
            continue
        header = " ".join(" ".join(line.split()) for line in section[:first])
        block = "\n".join(section)
        if (
            CONTRIBUTION.search(header)
            and YEAR.search(header)
            and POINTS.search(block)
            and sum(bool(_row_label(line)) for line in section[first:]) >= 2
        ):
            yield block


def _topics(text):
    # Economic releases use accounting labels for components discussed in ordinary language.
    text = re.sub(
        r"\b(?:consumer|household) spending\b|\b(?:personal|household(?: final)?) consumption expenditures?\b",
        "consumption",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"\b(?:gross domestic product(?: at market prices)?|GDP)\b",
        "gdp",
        text,
        flags=re.IGNORECASE,
    )
    return terms(text) - {
        "change",
        "real",
        "growth",
        "quarter",
        "rate",
        "private",
        "final",
        "total",
    }


def _rows(block, wanted):
    lines = block.splitlines()
    first = next((i for i, line in enumerate(lines) if _row_label(line)), len(lines))
    head = lines[:first]
    # A row section (e.g. annual percent change above the GDP headline) applies only
    # until the next section. A mixed column header (e.g. dollars and points) stays intact.
    boundary = next(
        (
            i
            for i, line in enumerate(head)
            if SECTION.match(line) and line.endswith(":")
        ),
        len(head),
    )
    header, scope = head[:boundary], head[boundary:]
    matches = []
    for i, line in enumerate(lines[first:], first):
        if SECTION.match(line) and not _row_label(line):
            scope = [line]
            if i + 1 < len(lines) and re.fullmatch(
                r"\s*(?:annual )?rates?:?", lines[i + 1], re.IGNORECASE
            ):
                scope.append(lines[i + 1])
            continue
        label = _row_label(line)
        if not label or not POINTS.search(" ".join(scope or header)):
            continue
        row_lines = [line]
        # Publishers wrap long row labels above the numeric line. Keep the
        # printed label together rather than attributing its figures to its tail.
        if i > first and (
            label[0].islower() or re.match(r"^\s*\d+\s+[A-Za-z]", lines[i - 1])
        ):
            previous = lines[i - 1]
            if (
                not _row_label(previous)
                and not SECTION.match(previous)
                and not previous.endswith(":")
            ):
                row_lines.insert(0, previous)
                label = previous.strip() + " " + label
        words = _topics(label)
        common = words & wanted
        if common:
            matches.append(
                RowMatch(common, len(words), i, tuple(scope), tuple(row_lines))
            )
    return header, matches


def _excerpt(header, scope, selected):
    # Keep period, measure and unit columns aligned. The table title and separate
    # section headings do not participate in column alignment.
    first = next((i for i, line in enumerate(header) if YEAR.search(line)), len(header))
    intro = [" ".join(line.split()) for line in header[:first]]
    cols = header[first:]
    ordered = sorted(selected, key=lambda row: row.position)
    lines = [*cols, *(line for row in ordered for line in row.lines)]
    width = max(map(len, lines))
    occupied = {i for line in lines for i, c in enumerate(line) if not c.isspace()}
    keep = [i for i in range(width) if i in occupied or i - 1 in occupied]
    aligned = [
        "".join(line[i] for i in keep if i < len(line)).rstrip() for line in lines
    ]
    units = [" ".join(line.split()) for line in scope]
    return "\n".join([*intro, *aligned[: len(cols)], *units, *aligned[len(cols) :]])


def contribution_rows(passages, editions, question, cutoff, chars):
    """Return original-page excerpts with full headers, complete rows and a hard character budget."""
    component_query = re.search(
        r"\b(?:GDP|gross domestic product)\b", question, re.IGNORECASE
    ) and re.search(
        r"\b(?:inventor(?:y|ies)|consumption|net exports|fixed investment)\b",
        question,
        re.IGNORECASE,
    )
    if chars <= 0 or not (QUESTION.search(question) or component_query):
        return []
    wanted = _topics(question)
    years = set(YEAR.findall(question))
    best, best_rank = [], None
    seen = set()
    for p in passages:
        if (
            p.kind != TABLE_KIND
            or p.edition not in editions
            or date.fromisoformat(p.available) > cutoff
            or p in seen
        ):
            continue
        seen.add(p)
        link = urlsplit(p.url)
        locator = re.fullmatch(r"p\. ([1-9]\d*)", p.locator)
        if (
            link.scheme != "https"
            or not link.hostname
            or not locator
            or p.url != f"{p.edition}#page={locator[1]}"
        ):
            continue
        # Final sales are on the real-growth table. "Receipts from sales"
        # in a contribution table measures a different flow.
        topics = wanted
        if SALES.search(question) and _bea(p.edition, p.url, p.locator):
            topics = _topics(
                re.sub(
                    r"\b(?:domestic )?final sales(?: of domestic product| to (?:private )?domestic purchasers)?\b",
                    "",
                    question,
                    flags=re.IGNORECASE,
                )
            )
        header, rows = _rows(p.text, topics)
        normalized = _source_lines(p.text)
        bea_components = (
            _bea(p.edition, p.url, p.locator)
            and normalized
            and CONTRIBUTIONS.fullmatch(normalized[0])
            and _aligned(p.edition, normalized)
        )
        if not QUESTION.search(question) and not bea_components:
            continue
        if bea_components:
            if years and str(_header(normalized)[1][0]) not in years:
                continue
        elif years and not years.intersection(YEAR.findall(" ".join(header))):
            continue
        found, groups = set(), {}
        while rows and sum(map(len, groups.values())) < 5:
            # Allocate space to distinct question components before narrower subcategories.
            def rank_row(row, covered=found):
                additional = len(row.topics - covered)
                return additional, additional / row.label_size, -row.position

            row = max(rows, key=rank_row)
            if not row.topics - found:
                break
            rows.remove(row)
            key = row.scope
            trial = {**groups, key: [*groups.get(key, []), row]}
            if sum(len(_excerpt(header, k, v)) for k, v in trial.items()) <= chars:
                groups = trial
                found.update(row.topics)
        if not groups:
            continue
        # The table covering the most requested concepts wins. Break ties stably.
        rank = (
            -len(found),
            -sum(
                len(r.topics) / r.label_size for group in groups.values() for r in group
            ),
            editions.index(p.edition),
            p.locator,
            p.text,
        )
        if best_rank is None or rank < best_rank:
            best_rank = rank
            best = [
                replace(p, kind="publisher_pdf", text=_excerpt(header, k, v))
                for k, v in groups.items()
            ]
    return best
