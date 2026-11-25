"""Recover dated, labeled component rows from statistical release tables."""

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
    if chars <= 0 or not QUESTION.search(question):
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
        header, rows = _rows(p.text, wanted)
        if years and not years.intersection(YEAR.findall(" ".join(header))):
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
