"""Account for independently worded requests in the original question before assigning research."""

import re

from scripts.focused_archive import terms

ASK = r"(?:to what (?:extent|degree)|under what|by how much|what|which|how|when|where|why|who(?:se)?|whether|can|did|does|do|is|are|will|would|should|compare|contrast|explain|estimate|calculate|quantify|identify|describe|assess|evaluate|discuss|give|state|name|include|provide|analy[sz]e|outline|predict)"
# Actions may occur in either case, including after a numbered or bulleted list.
BOUNDARY = re.compile(
    rf"[?;]\s*|(?<!\b[A-Z])(?<!\b[A-Z][a-z])\.\s+(?=[A-Z])|[,:]\s*(?=(?i:(?:and\s+)?{ASK})\b)|[–—]\s*(?=(?i:(?!which\b|who(?:se)?\b){ASK})\b)|\s+(?i:and)\s+(?=(?i:{ASK})\b)"
)
START = re.compile(rf"^(?:(?:and|also|please)\s+)*(?:{ASK})\b", re.IGNORECASE)
INSTRUCTION = re.compile(
    r"^(?:provide|use|include|give) (?:your |the |a )?(?:answer in|citations?\b|references?\b|bullet points?\b)",
    re.IGNORECASE,
)
PERCENT = re.compile(
    r"\b(?:what|which) (?:percent(?:age)?|proportion|fraction)\b|\b(?:percentage|fraction) (?:did|does|of .+? (?:did|does))\b",
    re.IGNORECASE,
)
PERCENT_ANSWER = re.compile(
    r"(?:\d\s*(?:%|per\s?cent|percentage points?)|\d\s*/\s*\d|\b(?:one|two|three)[ -](?:half|thirds?|quarters?)\b|\b(?:half|all|none) (?:of|the)\b)",
    re.IGNORECASE,
)


METRICS = {
    "revenue": r"(?:net |total )?sales|(?:total |net )?revenue[s]?",
    "operating income": r"operating (?:income|profit|loss)",
    "net income": r"net (?:income|earnings|profit|loss)",
    "bookings": r"(?:net |total )?bookings",
    "cash flow": r"(?:free|operating) cash flow",
    "capital expenditure": r"capital expenditures?|capex",
}
METRIC = "(?:" + "|".join(METRICS.values()) + ")"
PAIRED = re.compile(
    rf"\b({METRIC})\s+(?:and|versus|vs\.?)\s+({METRIC})\b", re.IGNORECASE
)
AMOUNT = re.compile(
    r"\bhow much|\bwhat (?:were|was|did [^?;]{1,55}? report)|^(?:state|report|give|quantify|calculate)\b",
    re.IGNORECASE,
)
CURRENCY = r"(?:[$£€¥]|USD|EUR|GBP|CAD|AUD|JPY|CNY|dollars?|euros?|yen|pounds?)"
FIGURE = r"[−-]?\d[\d,]*(?:\.\d+)?"
VALUE = re.compile(
    rf"{CURRENCY}\s*{FIGURE}|{FIGURE}\s*(?:{CURRENCY}|thousands?|millions?|billions?|trillions?|bn|mn)\b|\b(?:zero|break[ -]even)\b",
    re.IGNORECASE,
)
UNAVAILABLE = re.compile(
    r"\b(?:not (?:yet )?(?:disclosed|reported|available|determined)|undisclosed|unknown)\b",
    re.IGNORECASE,
)


def paired_metrics(clause):
    if not AMOUNT.search(clause):
        return []
    return [value for pair in PAIRED.findall(clause) for value in pair]


# Two outcomes of the same predicate can need different evidence. Only split direct
# objects. A conjunction in a subject, relational phrase, or company name is ambiguous.
_EFFECT = re.compile(
    r"\b(?:affect|impact|influence|alter|shape|threaten|undermine|weaken|strengthen)s?\s+",
    re.IGNORECASE,
)
_CONTEXT = re.compile(
    r"[,;:?!—–]|\s+(?:given|considering|while|amid(?:st)?|as (?:it|they|the company)|in light of)\b",
    re.IGNORECASE,
)
_RELATION = re.compile(
    r"\b(?:between|of|for|with|from|in|into|on|to|towards?|across|through|over|versus|including|such as|will|would|could|should)\b",
    re.IGNORECASE,
)


_OUTCOME = re.compile(
    r"\b(?:ab(?:ility|ilities)|allocations?|bandwidth|budgets?|capacit(?:y|ies)|capital|cash flows?|"
    r"competiti(?:ve|on)|confidence|costs?|debt|demands?|dynamics?|earnings|exposures?|"
    r"financ(?:e|ing|ial)|forecasts?|growth|guidance|income|investments?|leverag(?:e|ing)|"
    r"liabilit(?:y|ies)|liquidity|margins?|outcomes?|outlooks?|performances?|position(?:s|ing)?|"
    r"prices?|pricing|profit(?:s|ability)?|projections?|ratings?|recover(?:y|ies)|"
    r"resilien(?:ce|cy)|returns?|revenues?|risks?|sales|shares?|stabilit(?:y|ies)|"
    r"standings?|strateg(?:y|ies|ic)|targets?|timelines?|trajector(?:y|ies)|valu(?:e|ation)s?|"
    r"viabilit(?:y|ies)|volatilit(?:y|ies)|yields?)\b",
    re.IGNORECASE,
)


_RELATIVE_VERB = re.compile(
    r"which\s+(?:(?:has|have|had|was|were)\s+(?:\w+ed|been|hit|risen|fallen|grown)"
    r"|hit|fell|rose|grew|reported|generated)\b",
    re.IGNORECASE,
)


def question_parts(text):
    start = 0
    for separator in BOUNDARY.finditer(text):
        # A relative clause supplies context inside an existing question. An explicit
        # "and which" or a question following a preamble still starts its own request.
        if (
            separator.group().strip() == ","
            and START.match(text[start:].lstrip())
            and _RELATIVE_VERB.match(text, separator.end())
        ):
            continue
        yield text[start : separator.start()]
        start = separator.end()
    yield text[start:]


def outcome_pair(clause):
    matches = list(_EFFECT.finditer(clause))
    if len(matches) != 1 or not re.match(
        r"(?:how|to what (?:extent|degree))\b", clause, re.IGNORECASE
    ):
        return []
    tail = clause[matches[0].end() :]
    objects = _CONTEXT.split(tail, maxsplit=1)[0].strip()
    parts = re.split(r"\s+and\s+", objects, flags=re.IGNORECASE)
    if (
        len(parts) != 2
        or _RELATION.search(parts[0])
        or parts[0].count("(") != parts[0].count(")")
    ):
        return []
    # Keep qualifying context attached to the question. The locator must be an
    # original substring so that planner and reviewer contracts remain reproducible.
    parts[1] = re.split(
        r"\s+(?:given|relative to|as part of)\b",
        parts[1],
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    if any(
        not _OUTCOME.search(part)
        or len(terms(part)) < 2
        or len(part) > 115
        or re.fullmatch(METRIC, part, re.IGNORECASE)
        for part in parts
    ):
        return []
    return parts


def request_text(clause, question):
    if re.fullmatch(METRIC, clause, re.IGNORECASE):
        return (
            f"Give the reported figure for {clause} requested in the original question.",
            f"{question} {clause}",
        )
    if not START.search(clause):
        # Searching for a noun phrase alone loses the company and historical event.
        return f"Explain the requested effect on {clause}.", f"{clause}. {question}"
    return (clause if len(clause) >= 10 else "Explain " + clause), (
        clause if len(clause) >= 5 else "Explain " + clause
    )


def clauses(question):
    text = " ".join(question.split())
    found = []
    for part in question_parts(text):
        part = re.sub(
            r"^(?:(?:and|also|please)\s+)+", "", part.strip(" ,?;"), flags=re.IGNORECASE
        )
        if START.search(part) and not INSTRUCTION.search(part) and len(part) >= 3:
            found.extend(paired_metrics(part) or outcome_pair(part) or [part])
    return list(dict.fromkeys(found))


def missing(question, needs):
    """Match each request to its own anchor. A single blanket anchor cannot satisfy two requests."""
    used = set()
    missing = []
    for clause in clauses(question):
        target = clause.casefold()
        candidates = []
        for key, need in needs.items():
            if key in used:
                continue
            anchor = " ".join(need.anchor.split()).strip(" ?,;.").casefold()
            if re.fullmatch(METRIC, clause, re.IGNORECASE) and PAIRED.search(anchor):
                continue
            words = terms(anchor) & terms(target)
            if not words:
                continue
            if anchor in target or target in anchor:
                candidates.append((len(words), -abs(len(anchor) - len(target)), key))
        if candidates:
            used.add(max(candidates)[2])
        else:
            missing.append(clause)
    return missing


def quantitative_issue(anchor, body, citations=()):
    documented_gap = UNAVAILABLE.search(body) and any(
        UNAVAILABLE.search(c) for c in citations
    )
    if (
        PERCENT.search(anchor)
        and not PERCENT_ANSWER.search(body)
        and not documented_gap
    ):
        return "The question asks for a proportion. Supply the sourced percentage or fraction."
    if re.fullmatch(METRIC, anchor, re.IGNORECASE):
        group = next(
            p for p in METRICS.values() if re.fullmatch(p, anchor, re.IGNORECASE)
        )
        # Citation indices, document years and the heading cannot supply the requested figure.
        visible = re.sub(r"\[[^]]*\]\([^)]*\)|\[\d+\]|\b(?:19|20)\d{2}\b", "", body)
        if not any(
            re.search(r"\b(?:" + group + r")\b", sentence, re.IGNORECASE)
            and (
                VALUE.search(sentence)
                or (documented_gap and UNAVAILABLE.search(sentence))
            )
            for sentence in re.split(r"(?<=[a-z%])\.\s|;", visible)
        ):
            return f"Give a sourced amount or an explicit sourced qualification for {anchor}."
    return None


def repeated_recap(question, target, siblings):
    """Drop a whole-question recap only after narrower anchors account for every substantive word."""
    text = " ".join(question.casefold().split()).strip(" ?.!")
    anchor = " ".join(target.anchor.casefold().split()).strip(" ?.!")
    if (
        anchor != text
        or not re.match(
            r"(?:synthesi[sz]e|summari[sz]e|recap|bring together|integrate)\b",
            target.question,
            re.IGNORECASE,
        )
        or re.search(
            r"\b(?:synthesi[sz]e|summari[sz]e|recap|in summary|overall assessment)\b",
            text,
        )
    ):
        return False
    covered = [False] * len(text)
    distinct = set()
    for other in siblings:
        part = " ".join(other.anchor.casefold().split()).strip(" ?.!")
        if not part or part == text:
            continue
        for span in re.finditer(re.escape(part), text):
            covered[span.start() : span.end()] = [True] * len(part)
            distinct.add(part)
    remainder = "".join(
        " " if used else char for used, char in zip(covered, text, strict=True)
    )
    return len(distinct) >= 2 and not (
        set(re.findall(r"\w+", remainder)) - {"and", "then", "also", "please"}
    )
