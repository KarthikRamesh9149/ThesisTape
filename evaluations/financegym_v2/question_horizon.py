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


MEETING = re.compile(
    r"\{\{Q\|((?:January|February|March|April|May|June|July|August|September|October|November|December)"
    r"(?P<short>\}\})? (?:policy |monetary policy |rate )?(?:meeting|decision))(?(short)|\}\})"
)


MONTH_NAMES = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
MONTH_NAME = re.compile(r"\b(?:" + "|".join(MONTH_NAMES) + r")\b")


def requested_month(text, mode, question, units):
    """Reduce a unique next-month forecast to the month named by the question."""
    if mode != "conditional" or "{{Q|" not in text:
        return text
    dates = list(MONTH.finditer(question))
    months = MONTH_NAME.findall(question)
    if (
        len(dates) != 1
        or len(months) != 2
        or len(re.findall(r"\b(?:19|20)\d\d\b", question)) != 1
    ):
        return text
    start, year = dates[0][0].split()
    index = MONTH_NAMES.index(start)
    target = MONTH_NAMES[(index + 1) % 12]
    if months != [start, target] or not re.search(
        rf"\b(?:will|would|could|should|likely|expect\w*)\b[^.?!]*\b(?:in|for|during) {target}(?:\?|$)",
        question[dates[0].end() :],
        re.IGNORECASE,
    ):
        return text
    label = target + " " + str(int(year) + (index == 11))
    marker = "{{Q|" + label + "}}"
    if text.count(marker) != 1:
        return text
    prefix, _, suffix = text.partition(marker)
    sentence = (
        re.split(r"[.!?;]\s+", prefix)[-1] + " " + re.split(r"[.!?;]\s+", suffix)[0]
    )
    if (
        not re.search(r"\b(?:in|for|during) $", prefix)
        or not re.search(
            r"\b(?:would|expect\w*|likely|might|may|could|should)\b",
            sentence,
            re.IGNORECASE,
        )
        or re.match(r"(?:[\w/%+-]|[ ,.-]*\d| (?:of|on|in) \d)", suffix)
        or units(prefix, label, suffix)
    ):
        return text
    # The usual month check still has to validate the exact relation and units.
    return prefix + "{{Q|" + target + "}}" + suffix


def named_quarter_text(literal, question, mode, prefix, suffix):
    """Allow punctuation and optional 'of' only for the same question period."""
    if mode not in {"conditional", "interpretation"}:
        return None
    if re.search(
        r"(?i)\b(?:fiscal|calendar|fy)\s*$|[+\-−$£€%]\s*$|\w$", prefix
    ) or re.match(r"[\w%/+-]|\s*(?:\d|(?:of|on|in)\s+\d)", suffix, re.IGNORECASE):
        return None
    code = re.fullmatch(
        r"(fiscal|calendar) Q([1-4]) ((?:19|20)\d\d)", literal, re.IGNORECASE
    )
    if code:
        ordinal = ORDINAL[int(code[2]) - 1]
        period = rf"{ordinal}[ -]quarter (?:of )?{code[1]} {code[3]}"
    else:
        named = re.fullmatch(
            r"(?:the )?(first|second|third|fourth)[ -]quarter (?:of )?((?:19|20)\d\d)",
            literal,
            re.IGNORECASE,
        )
        if not named or re.search(
            r"\b(?:fiscal|calendar|FY\d*)\b", question, re.IGNORECASE
        ):
            return None
        period = rf"{named[1]}[ -]quarter (?:of )?{named[2]}"
    found = re.search(
        rf"(?<![\w-]){period}(?![\w/%+-]|[.,]\d)",
        question,
        re.IGNORECASE,
    )
    if not found:
        return None
    # Re-express quarter codes with the question's exact ordinal. This leaves
    # only the year to bind, never a free-standing invented Q-number.
    return found[0] if code else literal


def named_meeting(text, mode, question, units):
    """Unwrap a verbatim requested forecast horizon. Never infer a date or an outcome."""
    if mode not in {"conditional", "interpretation"} or "{{Q|" not in text:
        return text

    def plain(match):
        before, after = text[: match.start()], text[match.end() :]
        # The marker may cover the month alone or the whole named meeting.
        label = match[1].replace("}}", "")
        if (
            re.search(r"\b(?:at|for|during|into) the $", before, re.IGNORECASE)
            and re.search(
                r"\b(?:at|for|during|into) the " + re.escape(label) + r"\b", question
            )
            and re.search(
                r"\b(?:likely|likelier|unlikely|could|would|expect(?:s|ed)?|may|might|chance|probability)\b",
                re.split(r"[.!?]", before)[-1] + " " + re.split(r"[.!?]", after)[0],
                re.IGNORECASE,
            )
            and not re.match(r"(?:\w|[/-]|\s*(?:\d|(?:of|in|on)\s+\d))", after)
            and not units(before, label, after)
        ):
            return label
        return match[0]

    return MEETING.sub(plain, text)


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


def comparison_quarter(text, mode, question, units):
    """Render the requested ordinal, never add a year to an undated outlook."""
    if mode not in ("conditional", "interpretation") or "{{Q|" not in text:
        return text
    periods = list(
        re.finditer(
            r"\b(first|second|third|fourth)[ -]quarter\b", question, re.IGNORECASE
        )
    )
    years = re.findall(r"\b(?:19|20)\d\d\b", question)
    if (
        len(periods) != 2
        or len(years) != 1
        or re.search(r"\b(?:Q[1-4]|fiscal|calendar|FY)\b", question, re.IGNORECASE)
    ):
        return text
    prior, target = periods
    if not (
        question[prior.end() :].startswith(" " + years[0])
        and re.search(r"\bwill (?:the )?$", question[: target.start()], re.IGNORECASE)
        and re.match(
            r"[^?.!]*\bprior[ -]year quarter\b", question[target.end() :], re.IGNORECASE
        )
    ):
        return text
    start = ORDINAL.index(prior[1].lower())
    if target[1].lower() != ORDINAL[(start + 1) % 4]:
        return text
    label = target[0] + " " + str(int(years[0]) + (start == 3))
    marker = "{{Q|" + label + "}}"
    if text.count(marker) != 1:
        return text
    prefix, _, suffix = text.partition(marker)
    if units(prefix, label, suffix) or not re.match(r"\s+[a-zA-Z]", suffix):
        return text
    context = re.split(r"[.!?;]\s+", prefix)[-1]
    subject = re.search(r"\b([A-Z][\w&-]*)['’]s $", context)
    if subject and subject[0].rstrip().replace("’", "'") in question.replace("’", "'"):
        context = context[: subject.start()]
    if re.search(
        r"\b(?:lean (?:modestly )?toward[s]?|expect|project) $", context, re.IGNORECASE
    ):
        return prefix + target[0] + suffix
    if re.search(
        r"\b(?:lean|forecast|outlook|call)\b.*\bfor $", context, re.IGNORECASE
    ):
        return prefix + "the " + target[0].replace("-", " ") + suffix
    return text


def requested_successor(text, mode, question, units):
    """Use only the named next quarter. Do not print an inferred year as a fact."""
    if mode != "conditional" or "{{Q|" not in text:
        return text
    names = r"first|second|third|fourth"
    periods = list(
        re.finditer(rf"\b(?:({names})[ -]quarter|Q([1-4]))\b", question, re.IGNORECASE)
    )
    years = re.findall(r"\b(?:19|20)\d\d\b", question)
    if len(periods) != 2 or len(years) != 1:
        return text
    prior, target = periods
    basis = re.match(
        rf" (?:(fiscal|calendar) )?{years[0]}\b", question[prior.end() :], re.IGNORECASE
    )
    if not basis or re.search(
        r"\b(?:FY|fiscal|calendar)\b",
        question[: prior.end()] + " " + question[prior.end() + basis.end() :],
        re.IGNORECASE,
    ):
        return text

    def number(m):
        return ORDINAL.index(m[1].lower()) + 1 if m[1] else int(m[2])

    n = number(prior)
    if number(target) != n % 4 + 1 or not re.search(
        r"\b(?:will|likely|expect\w*|would|could|should)\b[^?.!]*$",
        question[prior.end() : target.start()],
        re.IGNORECASE,
    ):
        return text
    qualifier = (basis[1] + " ") if basis[1] else ""
    year = int(years[0]) + (n == 4)
    ordinal = ORDINAL[n % 4] + " quarter"
    marker = re.compile(
        rf"\{{\{{Q\|(?:the )?(?:{ordinal}|Q{n % 4 + 1}) (?:of )?{qualifier}{year}\}}\}}",
        re.IGNORECASE,
    )

    def horizon(m):
        prefix, suffix = text[: m.start()], text[m.end() :]
        sentence = (
            re.split(r"[.?!;]\s+", prefix)[-1] + " " + re.split(r"[.?!;]\s+", suffix)[0]
        )
        if (
            not re.search(
                r"\b(?:in|during|for|into|through) (?:the )?$", prefix, re.IGNORECASE
            )
            or not re.search(
                r"\b(?:would|expect\w*|likely|could|should|might|may)\b",
                sentence,
                re.IGNORECASE,
            )
            or re.match(
                r"(?:[\w/%+-]|\s*(?:\d|(?:of|in|on)\s+\d))", suffix, re.IGNORECASE
            )
            or units(prefix, m[0], suffix)
        ):
            return m[0]
        return ("" if prefix.lower().endswith("the ") else "the ") + ordinal

    return marker.sub(horizon, text)


def relative_quarter(text, mode, question, units):
    """Only convert the unique successor of a stated period to the requested relative label."""
    text = requested_successor(text, mode, question, units)
    text = comparison_quarter(text, mode, question, units)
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
