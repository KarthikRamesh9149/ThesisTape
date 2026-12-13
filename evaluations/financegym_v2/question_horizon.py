"""Render an unambiguous question horizon without asserting an inferred event date."""

import re
from datetime import date, datetime

ORDINAL = ("first", "second", "third", "fourth")
BASE = re.compile(
    r"\b(fiscal|calendar) (?:Q([1-4])|(first|second|third|fourth)[ -]quarter)"
    r" (?:of )?((?:19|20)\d\d)\b",
    re.IGNORECASE,
)
NEXT = re.compile(
    r"\{\{Q\|(fiscal|calendar) Q([1-4]) ((?:19|20)\d\d)\}\}", re.IGNORECASE
)
EVENT = re.compile(
    r"^(On |At the )\{\{Q\|((?:[1-9]|[12]\d|3[01]) ([A-Za-z]+ (?:19|20)\d\d))\}\}"
)
MONTH = re.compile(
    r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December) (?:19|20)\d\d\b"
)
QUARTER_END = re.compile(
    r"^For the three months ended (([A-Z][a-z]+) ([1-9]|[12]\d|3[01])), (?=[A-Za-z])"
)
ISSUER = re.compile(r"^https://www\.sec\.gov/Archives/edgar/data/(\d+)/")


def printed_quarter_end(text, mode, question, cutoff, witnesses, passages):
    """Bind an unmarked reporting date only when the cited filing and table agree."""
    match = QUARTER_END.match(text)
    if not match or mode != "fact":
        return text
    issuers, ends = set(), set()
    for pid in witnesses:
        source = passages[pid]
        issuer = ISSUER.match(source.get("url", ""))
        if not issuer or source.get("kind") not in {"sec_filing", "sec_current_report"}:
            return text
        issuers.add(issuer[1])
        if source["kind"] == "sec_filing":
            end = re.search(
                r"\bperiod ended (\d{4}-\d\d-\d\d)$", source.get("locator", "")
            )
            if not end:
                return text
            ends.add(date.fromisoformat(end[1]))
    if len(issuers) != 1 or len(ends) != 1:
        return text
    end = ends.pop()
    year = end.year
    if (
        match[1] != f"{end:%B} {end.day}"
        or set(re.findall(r"\b(?:19|20)\d\d\b", question)) != {str(year)}
        or not re.search(rf"\b{match[2]} (?:quarter {year}|{year} quarter)\b", question)
        or any(
            not (end.isoformat() <= passages[pid].get("available", "") <= cutoff)
            for pid in witnesses
        )
    ):
        return text

    # A table may repeat the same quarterly heading for several measures.
    # Reject mixed durations, different dates, and a quote cropped out of
    # a larger conflicting heading. Both years must appear in printed order.
    header = re.compile(
        r"(?:^|\| )((?:Three Months Ended )+\| "
        rf"(?:{match[1]},? )+\| (?:\([^|()]*\) )?"
        rf"{year} {year - 1}(?: % Change(?: {year} {year - 1} % Change)*)?) \| "
    )
    candidates = []
    for pid, quotes in witnesses.items():
        source = passages[pid]
        if source["kind"] != "sec_current_report":
            continue
        printed = header.findall(" ".join(source["text"].split()))
        if len(printed) == 1 and any(header.findall(q) == printed for q in quotes):
            candidates.append(pid)
    if len(candidates) != 1:
        return text
    marker = "{{" + candidates[0] + "|" + match[1] + "}}"
    return text[: match.start(1)] + marker + text[match.end(1) :]


def relative_quarter(text, mode, question, units):
    """Only convert the unique successor of a stated period to the requested relative label."""
    if not NEXT.search(text) or not re.search(
        r"\bnext quarter\b", question, re.IGNORECASE
    ):
        return text
    base = list(BASE.finditer(question))
    if len(base) != 1 or len(re.findall(r"\b(?:19|20)\d\d\b", question)) != 1:
        return text
    basis, number, ordinal, year = base[0].groups()
    q = int(number) if number else ORDINAL.index(ordinal.lower()) + 1
    if re.search(
        r"\b(?:Q[1-4]|(?:first|second|third|fourth)[ -]quarter)\b",
        BASE.sub("", question),
        re.IGNORECASE,
    ):
        return text

    def render(m):
        prefix, suffix = text[: m.start()], text[m.end() :]
        if (m[1].lower(), int(m[2]), int(m[3])) != (
            basis.lower(),
            q % 4 + 1,
            int(year) + (q == 4),
        ):
            return m[0]
        if units(prefix, m[0], suffix) or re.match(r"[\w%]", suffix):
            return m[0]
        horizon = re.search(
            r"\b(?:forecast covers|call is for) $", prefix, re.IGNORECASE
        )
        context = re.split(r"[.!?;]\s+", prefix)[-1]
        future = r"\b(?:expect(?:s|ed)?|would|should|could|might|likely|project(?:s|ed)?|forecast(?:s|ed)?)\b"
        projected = mode in ("conditional", "interpretation") and (
            re.search(future, context, re.IGNORECASE)
            or (
                re.fullmatch(r"(?:In|During|For) ", context, re.IGNORECASE)
                and re.search(future, re.split(r"[.!?;]\s+", suffix)[0], re.IGNORECASE)
            )
            or (
                mode == "conditional"
                and re.match(r"If\b", context, re.IGNORECASE)
                and "," not in context
                and re.match(r", ", suffix)
            )
        )
        if (
            projected
            and re.match(
                r" (?:revenue|sales|earnings|profit|output|demand)\b",
                suffix,
                re.IGNORECASE,
            )
            and re.search(
                r"\b(?:lift|raise|reduce|lower|boost|cut|increase|decrease|support|expect|project) (?:total )?(?:reported )?$",
                context,
                re.IGNORECASE,
            )
        ):
            return "next-quarter"
        if horizon or (
            projected and re.search(r"\b(?:in|during|for) $", prefix, re.IGNORECASE)
        ):
            return "the next quarter"
        return m[0]

    return NEXT.sub(render, text)


def month_of_decision(text, mode, question, cutoff, witnesses, passages):
    """Remove a day the question never supplied. An archive date cannot prove an event date."""
    m = EVENT.match(text)
    if not m or mode != "fact" or m[2] in question:
        return text
    tail = text[m.end() :]
    if (m[1] == "On " and not tail.startswith(", ")) or (
        m[1] == "At the "
        and not re.match(r" (?:decision|meeting)\b", tail, re.IGNORECASE)
    ):
        return text
    if (
        MONTH.findall(question) != [m[3]]
        or not re.search(
            rf"\b{re.escape(m[3])} (?:policy |interest rate |monetary policy )?(?:decision|meeting)\b",
            question,
            re.IGNORECASE,
        )
        or re.search(
            r"\b(?:when|day|date|deadline|before|after|by|[0-9]{1,2})\b|\bon (?:which|what)\b",
            question,
            re.IGNORECASE,
        )
    ):
        return text
    try:
        stamp = datetime.strptime(m[2], "%d %B %Y").date().isoformat()
    except ValueError:
        return text
    if stamp > cutoff or any(m[2] in q for group in witnesses.values() for q in group):
        return text
    # Restrict the fallback to a contemporaneous, explicitly month-labelled
    # source. Only the month survives to the normal claim checks and review.
    if not any(
        passages[pid].get("available") == stamp
        and any(
            m[3] in MONTH.findall(passages[pid].get(k, "")) for k in ("title", "text")
        )
        for pid in witnesses
    ):
        return text
    return ("In " if m[1] == "On " else m[1]) + "{{Q|" + m[3] + "}}" + tail
