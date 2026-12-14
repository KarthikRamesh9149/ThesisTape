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


def bind_quarter_codes(text, mode, question, units):
    """Tag verbatim quarter labels in forecasts. Never infer a year or a fact."""
    if mode not in {"conditional", "interpretation"} or "Q" not in text:
        return text
    code = re.compile(r"\b(?:(fiscal|calendar) )?(Q[1-4])\b", re.IGNORECASE)
    asked = {m[2].upper() for m in code.finditer(question)}
    if len(asked) < 2:
        return text

    def bind(m):
        if m[0].startswith("{{") or not m[2] or m[2] not in asked:
            return m[0]
        basis = m[1]
        if basis and not re.search(rf"\b{re.escape(m[0])}\b", question, re.IGNORECASE):
            return m[0]
        before, after = text[: m.start()], text[m.end() :]
        if (
            re.search(
                r"[\w$£€¥%./+-]$|\b(?:FY|year|calendar|fiscal)\s*$",
                before,
                re.IGNORECASE,
            )
            or re.match(
                r"[-/%+]|[ ,.-]*\d| (?:of |FY|fiscal |calendar )", after, re.IGNORECASE
            )
            or units(before, m[0], after)
        ):
            return m[0]
        temporal = re.search(
            r"\b(?:in|by|to|than|for|from|versus|vs\.?|below|above|during|through|exceed(?:ing)?|match(?:ing)?) $",
            before,
            re.IGNORECASE,
        ) or re.match(
            r"(?:['’]s\b| (?:growth|rate|pace|level|earnings|sales|orders|revenue|data|performance|results|comparable|year.over.year)\b)",
            after,
            re.IGNORECASE,
        )
        if not temporal:
            return m[0]
        return (basis + " " if basis else "") + "{{Q|" + m[2] + "}}"

    # Preserve existing evidence and question markers byte for byte.
    return re.sub(r"\{\{[^{}]*\}\}|" + code.pattern, bind, text, flags=re.IGNORECASE)


def labelled_quarter(text, mode, question, units):
    """Preserve a verbatim period when the writer marked the qualifier with the quarter."""

    def replace(m):
        before, after = text[: m.start()], text[m.end() :]
        if (
            not re.search(rf"\b{m[1]} {m[2]}\b(?![ ,.-]*\d| (?:FY|of)\b)", question)
            or re.search(r"\b(?:fiscal|calendar|FY|year) $", before, re.IGNORECASE)
            or re.match(r"(?:[\w/%+-]|[ ,.-]*\d| (?:of |FY|fiscal |calendar ))", after)
            or units(before, m[1] + " " + m[2], after)
        ):
            return m[0]
        if mode == "fact" and not (
            re.search(
                r"\b(?:benchmark|comparator|baseline) for $", before, re.IGNORECASE
            )
            and re.match(r" (?:is|was) ", after)
            or re.search(
                r"\b(?:forecast|outlook|projection) is for (?:the (?:full )?)?$",
                before,
                re.IGNORECASE,
            )
            and re.match(r"(?:[,.] |\.$| (?:versus|relative to|compared with) )", after)
        ):
            return m[0]
        return m[1] + " {{Q|" + m[2] + "}}"

    return re.sub(r"\{\{Q\|(fiscal|calendar) (Q[1-4])\}\}", replace, text)


def forecast_wording(question):
    """Offer verbatim horizon labels without supplying a date or an answer."""
    relation = re.compile(
        r"\b(in|for|by|during|through|before|after|until|into) "
        rf"({MONTH_NAME.pattern}|(?:the )?(?:first|second|third|fourth)[ -]quarter|Q[1-4])"
        r"\b(?!['’]|[ ,.-]*\d| (?:of |FY|fiscal |calendar )| \w* ?(?:meeting|decision)\b)"
    )
    labels = []
    for m in relation.finditer(question):
        clause = re.split(r"[?!.;]\s+", question[: m.start()])[-1]
        if not re.search(
            r"\b(?:will|would|could|should|likely|expect\w*|forecast\w*)\b",
            clause,
            re.IGNORECASE,
        ):
            continue
        # An ordinal needs no numeric marker. For standalone months keep the
        # exact preposition required by the compiler and the conditional mode.
        label = m[2]
        if MONTH_NAME.fullmatch(label) or re.fullmatch(r"Q[1-4]", label):
            label = "{{Q|" + label + "}}"
        labels.append(m[1] + " " + label)
    for m in re.finditer(
        r"\b(in|for|during) (fiscal|calendar) (Q[1-4]) relative to (Q[1-4])(?=[?.]|$)",
        question,
    ):
        if m[3] != m[4] and re.search(
            r"\b(?:will|would|could|likely)\b[^?.!]*$",
            question[: m.start()],
            re.IGNORECASE,
        ):
            labels.append(
                m[1] + " " + m[2] + " {{Q|" + m[3] + "}} relative to {{Q|" + m[4] + "}}"
            )
    if not labels:
        return {}
    return {
        "forecast_period_wording": {
            "phrases": list(dict.fromkeys(labels))[:4],
            "scope": "For conditional forecasts use this exact wording, without adding a year. Cite dated evidence for facts and any event date.",
        }
    }


def verify_month_baseline(month, suffix, witnesses, passages, question):
    """A historical baseline in a forecast still needs its own dated witness."""
    from scripts import research_desk_agent as core

    from . import publisher_search as ps

    marker = core.MARK.match(suffix[3:])
    if not marker or marker[1] not in witnesses:
        raise ValueError("Cite a printed figure for the comparison month")
    pid, value = marker[1], marker[2]
    source = passages[pid]
    sentences = [
        sentence
        for sentence in re.split(r"(?<=[.?!])\s+", source["text"])
        if core.literal_in(value, sentence)
        and any(
            core.literal_in(value, quote) and (quote in sentence or sentence in quote)
            for quote in witnesses[pid]
        )
    ]
    if len(sentences) == 1:
        sentence = sentences[0]
        named = set(MONTH_NAME.findall(sentence))
        if named == {month}:
            # A repeated month name is not evidence for an observation from another year.
            stamp = rf"\b{re.escape(month)}\s+((?:19|20)\d{{2}})\b"
            expected = set(re.findall(stamp, question))
            printed = set(re.findall(stamp, sentence))
            if (
                len(expected) <= 1
                and len(printed) <= 1
                and (not expected or printed == expected)
            ):
                return
        # The annual BLS headline uses the preceding edition heading for its period.
        url = source.get("edition", "")
        if (
            not named
            and url.startswith(f"https://{ps.LABOUR}{ps.CPI_PATH}")
            and source.get("locator") == "p. 1"
            and source.get("url") == url + "#page=1"
            and source.get("kind") == "publisher_pdf"
        ):
            edition = ps.cpi_reference(url, source.get("available", ""), question)
            if (
                edition
                and edition.strftime("%B") == month
                and ps.cpi_headline(source["text"], edition)
                and re.match(
                    r"Over the last 12 months, the all items index ",
                    sentence,
                    re.IGNORECASE,
                )
            ):
                return
    raise ValueError("The printed figure does not establish the comparison month")


def paired_month(literal, question, mode, prefix, suffix):
    """Allow a forecast month and a possessive comparison, never a calendar date."""
    explicit = mode == "interpretation" and re.search(
        r"\b(?:I|we) (?:tentatively )?(?:forecast|expect|project|anticipate)\b",
        prefix,
        re.IGNORECASE,
    )
    if mode != "conditional" and not explicit:
        return False
    m = re.search(
        rf"\b(?:Will|Would|Could|Should|Is)\b[^?!.]*?\b(?:higher|lower|greater|less|larger|smaller)"
        rf" in ({MONTH_NAME.pattern}) than in ({MONTH_NAME.pattern})\?\s*$",
        question,
    )
    if (
        not m
        or m[1] == m[2]
        or not re.search(
            r"\b(?:if|expect|lean|forecast|likely|would|could|should|might)\b",
            prefix,
            re.IGNORECASE,
        )
    ):
        return False
    if literal == m[1]:
        return bool(
            re.search(r"\b(?:first|first reported|the) $", prefix)
            and re.match(
                r" (?:unadjusted |adjusted |monthly |annual |headline |core |growth |rate\b)",
                suffix,
            )
        )
    return bool(
        literal == m[2]
        and re.search(r"\b(?:exceed|below|above|match|than) $", prefix)
        and re.match(r"['’]s \{\{P[1-9]\d*\|", suffix)
    )


def release_month(text, mode, question, units):
    """Recognise the reporting month of a first estimate, never its publication date."""
    if mode not in {"conditional", "interpretation"} or "{{Q|" not in text:
        return text
    months = MONTH_NAME.findall(question)
    if len(months) != 2 or months[0] == months[1]:
        return text
    start, target = months
    if not re.search(
        rf"(?i)\b(?:will|would|could|expect\w*)\b[^.?!]*\b(?:first|initial|advance) (?:{target} (?:release|estimate|print)|(?:release|estimate|print) for {target})\b(?![\s,.-]*\d)",
        question,
    ):
        return text
    years = re.findall(r"\b(?:19|20)\d\d\b", question)
    allow = [target]
    if (
        len(years) == 1
        and start + " " + years[0] in question
        and MONTH_NAMES[(MONTH_NAMES.index(start) + 1) % 12] == target
    ):
        allow.append(f"{target} {int(years[0]) + (start == 'December')}")

    def replace(m):
        prefix, suffix = text[: m.start()], text[m.end() :]
        if (
            m[1] not in allow
            or units(prefix, m[1], suffix)
            or re.match(r"(?:[^\W\s]|[/%+-]|[ ,.-]*\d| (?:of|on|in) \d)", suffix)
        ):
            return m[0]
        if (
            re.search(r"\b(?:first|initial|advance) $", prefix, re.IGNORECASE)
            and re.match(
                r" (?:release|estimate|print)\b(?![ ,.-]*\d)", suffix, re.IGNORECASE
            )
            or re.search(
                r"\b(?:first|initial|advance) (?:release|estimate|print) for $",
                prefix,
                re.IGNORECASE,
            )
        ):
            return target
        return m[0]

    return re.sub(r"\{\{Q\|([^{}|]+)\}\}", replace, text)


def statement_quarters(text, question, witnesses, passages, units):
    """Translate only a quoted three-month column to its literal calendar end."""
    if re.search(r"\bfiscal\b|\bFY\s*\d", question, re.IGNORECASE):
        return text
    from .issuer_events import statement_basis

    def replace(m):
        q, year = int(m[1]), m[2]
        ending = ("March 31", "June 30", "September 30", "December 31")[q - 1]
        if (
            units(text[: m.start()], "", text[m.end() :])
            or re.search(
                r"\b(?:fiscal|FY|calendar)\s*$|[\w$£€¥%./+-]$",
                text[: m.start()],
                re.IGNORECASE,
            )
            or re.match(r"[\w/%+-]|[ ,.-]*\d", text[m.end() :])
        ):
            return m[0]
        explicit = re.findall(
            rf"\b{ORDINAL[q - 1]}[ -]quarter(?: of)? {year}\b", question, re.IGNORECASE
        )
        if len(explicit) == 1:
            return "{{Q|" + explicit[0] + "}}"
        choices = []
        for pid, quotes in witnesses.items():
            row = passages[pid]
            cells = row["text"].split(" | ")
            if (
                len(cells) < 5
                or cells[1] != "Three Months Ended " + ending + ","
                or not re.fullmatch(r"20\d\d 20\d\d", cells[2])
                or year not in cells[2].split()
                or not any(" | ".join(cells[1:3]) in x for x in quotes)
            ):
                continue
            latest, previous = cells[2].split()
            if int(latest) != int(previous) + 1 or not re.search(
                rf"\b(?:{ORDINAL[q - 1]}[ -]quarter(?: of)?|Q{q}) {latest}\b",
                question,
                re.IGNORECASE,
            ):
                continue
            # Bind the year to a subsequently cited same-statement number
            # from that column, never a year merely repeated on the page.
            values = re.findall(
                r"\{\{" + re.escape(pid) + r"\|([^{}]+)\}\}", text[m.end() :]
            )
            if not values:
                continue
            literal = values[0]
            rows = [part for part in cells[3:] if literal in part.split()]
            if len(rows) != 1 or not statement_basis(row, literal, passages.values()):
                continue
            numbers = re.findall(r"(?:^| )(\(?\d[\d,]*(?:\.\d+)?\)?)(?= |$)", rows[0])
            if (
                len(numbers) != 2
                or numbers.count(literal) != 1
                or numbers[cells[2].split().index(year)] != literal
            ):
                continue
            choices.append(
                "{{"
                + pid
                + "|"
                + cells[1].rstrip(",")
                + "}}, {{"
                + pid
                + "|"
                + year
                + "}}"
            )
        return choices[0] if len(choices) == 1 else m[0]

    text = re.sub(r"\{\{Q\|Q([1-4]) (20\d\d)\}\}", replace, text)

    def printed(m):
        pid = m[2]
        if pid not in witnesses:
            return m[0]
        heading = f"Three Months Ended {m[1]}, | {m[3]} {m[4]}"
        row = passages[pid]
        if (
            row.get("kind") == "sec_current_report"
            and " statement " in row.get("locator", "")
            and int(m[3]) == int(m[4]) + 1
            and " | " + heading + " | " in row["text"]
            and any(heading in quote for quote in witnesses[pid])
        ):
            return m[0].replace(m[1], "{{" + pid + "|" + m[1] + "}}")
        return m[0]

    return re.sub(
        r"(?i:\bthree months ended) (March 31|June 30|September 30|December 31), \{\{(P[1-9]\d*)\|(20\d\d)\}\} (?:versus|and|vs\.) \{\{\2\|(20\d\d)\}\}",
        printed,
        text,
    )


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


def printed_day(text, witnesses, passages, cutoff, units):
    """Recover an exact parenthesised date alongside a stated day of the week.

    The ordinary number parser rejects a parenthesised loss. Copy the full
    printed calendar phrase in a date context without changing that rule.
    """
    if not text.startswith("On {{P"):
        return text
    match = re.match(
        r"On \{\{(P[1-9]\d*)\|([1-9]|[12]\d|3[01]) ("
        + "|".join(MONTH_NAMES)
        + r")\}\}, ",
        text,
    )
    if not match or match[1] not in witnesses or units("", "", text[match.end() :]):
        return text
    available = passages[match[1]].get("available")
    if not available or available > cutoff:
        return text
    try:
        pub = date.fromisoformat(available)
        day = date(pub.year, MONTH_NAMES.index(match[3]) + 1, int(match[2]))
    except ValueError:
        return text
    if not 0 <= (pub - day).days <= 14:
        return text
    literal = f"{day:%A} ({match[2]} {match[3]})"
    if not any("on " + literal + "," in quote for quote in witnesses[match[1]]):
        return text
    return "On {{" + match[1] + "|" + literal + "}}, " + text[match.end() :]
