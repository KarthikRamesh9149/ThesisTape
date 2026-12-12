"""Render an unambiguous question horizon without asserting an inferred event date."""

import re
from datetime import datetime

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
