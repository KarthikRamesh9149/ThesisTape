"""Look up a specific monthly Canadian CPI vintage and verify the reference period."""

import itertools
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


def core_pair(text, pid, literal, quotes, display):
    """Bind the last two core columns together, including duplicate values on other rows."""
    found = list(
        re.finditer(
            r"((?:[A-Z][a-z]+ ){6})((?:20\d\d ){6})year-over-year % change", text
        )
    )
    ordered = list(
        re.finditer(r"(?:[A-Z][a-z]+ 20\d\d ){6}year-over-year % change", text)
    )
    found.extend(ordered)
    if len(found) != 1 or not any(found[0][0] in q for q in quotes):
        return None
    header = found[0]
    if ordered:
        pairs = re.findall(r"([A-Z][a-z]+) (20\d\d)", header[0])
        names, years = map(list, zip(*pairs, strict=True))
    else:
        names, years = header[1].split(), header[2].split()
    if not all(m.lower() in MONTHS for m in names):
        return None
    periods = [
        12 * int(y) + MONTHS[m.lower()] for m, y in zip(names, years, strict=True)
    ]
    if any(b != a + 1 for a, b in itertools.pairwise(periods)):
        return None
    tag = r"\{\{" + re.escape(pid) + r"\|(-?\d+\.\d)\}\}%"
    # All references with this ID in the sentence must be anchored, even if the
    # same number occurs legitimately in a different comparison.
    marker = "{{" + pid + "|"
    hits = [line for line in re.split(r"[.!?;]\s+", display) if marker in line]
    if not hits:
        return None
    data = text[header.end() :].split(" index (", 1)[0]
    for clause in hits:
        if not re.search(
            r"year.over.year|12.month|annual", clause, re.IGNORECASE
        ) or re.search(
            r"monthly|month.over.month|seasonally adjusted|percentage points?",
            clause,
            re.IGNORECASE,
        ):
            return None
        if re.findall(r"\b(?:" + "|".join(MONTHS) + r")\b", clause.lower()) != [
            s.lower() for s in names[-2:]
        ]:
            return None
        if not re.search(
            r"\b" + names[-2] + r"(?: " + years[-2] + ")? to " + names[-1] + r"\b",
            clause,
            re.IGNORECASE,
        ):
            return None
        if any(y != years[-1] for y in re.findall(r"\b20\d\d\b", clause)):
            return None
        pairs = list(
            re.finditer(
                r"\b(CPI-(?:median|trim|common)) from " + tag + " to " + tag,
                clause,
                re.IGNORECASE,
            )
        )
        if not pairs or len(pairs) * 2 != clause.count(marker):
            return None
        for pair in pairs:
            rows = list(
                re.finditer(
                    r"\b"
                    + re.escape(pair[1])
                    + r"(?:\d+(?:,\d+)*)?((?: -?\d+\.\d){6})(?![.\d]| -?\d)",
                    data,
                    re.IGNORECASE,
                )
            )
            if len(rows) != 1 or "Table " in data[: rows[0].start()]:
                return None
            if not any(rows[0][0] in q for q in quotes) or rows[0][1].split()[
                -2:
            ] != list(pair.groups()[1:]):
                return None
    return header[0] if marker + literal + "}}%" in display else None


def annual_basis(p, pid, literal, quotes, display):
    """Resolve the last annual column only on a quoted Canadian CPI table."""
    if (
        p.get("kind") != "publisher_pdf"
        or not p["edition"].startswith(HOST + "/")
        or not re.fullmatch(r"-?\d+\.\d", literal)
    ):
        return None
    text = p["text"]
    marker = "{{" + pid + "|" + literal + "}}"
    prefix, sep, suffix = display.partition(marker)
    if not sep:
        return None
    if "year-over-year % change" in text and "CPI-" in display:
        return core_pair(text, pid, literal, quotes, display)
    before = re.split(r"[.;]\s+", prefix)[-1]
    claim = before + " " + re.split(r"[.;]\s+", suffix)[0]
    annual = r"(?:year.over.year|12.month|annual)"
    same = bool(
        re.search(r"same basis", claim, re.IGNORECASE)
        and re.search(annual, prefix, re.IGNORECASE)
    )
    if not same and not re.search(annual, claim, re.IGNORECASE):
        return None
    if re.search(r"month.over.month|monthly|seasonally adjusted", claim, re.IGNORECASE):
        return None
    if (
        "major components and special aggregates, Canada" in text
        and "Not seasonally adjusted" in text
    ):
        match = re.search(r"Relative .*?% \(2002=100\) % change", text)
        if not match or not any(match[0] in q for q in quotes):
            return None
        header = match[0]
        months = re.findall(r"\b(?:" + "|".join(MONTHS) + r")\b", header.lower())
        years = list(map(int, re.findall(r"\b20\d\d\b", header.partition("%")[0])))
        if len(months) != 7 or len(years) != 6:
            return None
        m = months[0]
        end = date(years[-1], MONTHS[m], 1)
        prior = end - timedelta(days=1)
        prev = month_name[prior.month].lower()
        if months != [m, prev, m, prev, m, m, m] or years not in (
            [end.year - 1, prior.year, end.year, end.year, end.year - 1, end.year],
            [end.year - 1, end.year - 1, prior.year, end.year, end.year, end.year],
        ):
            return None
        if not same and not re.search(r"\b" + m + r"\b", claim, re.IGNORECASE):
            return None
        for row in quotes:
            label = re.fullmatch(
                r"([a-zA-Z][a-zA-Z ,'-]+?)\d?((?: -?\d+(?:\.\d+)?){6})", row
            )
            if not label or label[2].split()[-1] != literal:
                continue
            if not re.search(
                r"\b" + re.escape(label[1]) + r"\b", before, re.IGNORECASE
            ):
                continue
            if text.count(row) != 1 or row not in text[match.end() :]:
                continue
            prior_text, _, rest = text[match.end() :].partition(row)
            if re.search(r"Table \d+", prior_text) or re.match(r"[.\d]| -?\d", rest):
                continue
            return header
    if not re.search(
        r"Main contributors to the 12.month and 1.month change in the Consumer Price Index",
        text,
    ):
        return None
    for q in quotes:
        match = re.match(
            PERIOD
            + r" to "
            + PERIOD
            + r" % change Main contributors to the 12.month change Main (?:upward|downward) contributors",
            q,
            re.IGNORECASE,
        )
        if (
            not match
            or q not in text
            or match[1] != match[3]
            or int(match[2]) + 1 != int(match[4])
        ):
            continue
        if not re.search(r"\b" + match[3] + r"\b", display, re.IGNORECASE):
            continue
        section = q[match.end() :]
        if re.search(r"\b(?:Table \d|1.month change|% change)", section, re.IGNORECASE):
            continue
        for cells in re.finditer(
            r"([a-zA-Z][a-zA-Z ,'-]*?) (-?\d+\.\d)(?= |$)", section
        ):
            label = cells[1].strip().lower()
            if cells[2] == literal and re.search(
                r"\b" + re.escape(label) + r"s?\b", before, re.IGNORECASE
            ):
                return match[0]
    return None
