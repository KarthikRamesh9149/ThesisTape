"""Locate requested future consequences in the question before searching for evidence."""

import re

from . import coverage, forecasting

POLITE = re.compile(r"^(?:can|could|would) you (?:please )?", re.IGNORECASE)
FORWARD_ASK = re.compile(
    r"^(?:(?:how|what|which|when|where|why|to what (?:extent|degree))\b.{0,24}?\b)?"
    r"(?:will|would|could|might|may|can)\b|^(?:predict|forecast)\b",
    re.IGNORECASE,
)
BACKWARD_ASK = re.compile(
    r"^(?:(?:how|why|what|when|which|where|to what (?:extent|degree))\s+)?"
    r"(?:did|had|has|have|was|were)\b|^who\b",
    re.IGNORECASE,
)
REPORT = re.compile(
    r"\b(?:report(?:ed)?|announc(?:e|ed)|guid(?:e|ed|ance)|expect(?:ed|ations?)?|"
    r"predict(?:ed|ions?)?|forecast(?:s|ed)?|project(?:ed|ions?)?|estimat(?:e[ds]?|ions?)|"
    r"revis(?:e[ds]?|ions?)|anticipat(?:e[ds]?|ion)|outlook|(?:price|profit) targets?)\b",
    re.IGNORECASE,
)
EFFECT = re.compile(
    r"\b(?:affect|alter|change|drive|impact|influence|inform|shape|signal|suggest|"
    r"strengthen|threaten|undermine|weaken|offset|improve|determine|mean|imply|implies|depend)"
    r"(?:s|ing)?\b\s*",
    re.IGNORECASE,
)
PROSPECT = re.compile(
    r"\b(?:outlook|long[- ](?:term|run)|future|forward[- ]looking|prospects?|"
    r"likelihood|probabilit(?:y|ies)|feasibility|viability|sustainability|durability|"
    r"(?:ability|capacity|potential|scope|room) (?:to|for)|(?:next|coming|upcoming) "
    r"(?:year|quarter|month|meeting|decision|release|season)|(?:ahead of|heading into)|"
    r"(?:buyout|takeover|transaction|recovery|upside|downside) potential|conditional on|whether .{0,40}can)\b",
    re.IGNORECASE,
)
CONTINGENT_EVENT = re.compile(
    r"\b(?:closing|deal|transaction|completion|approval) (?:certainty|chances?|probability)\b"
    r"|\b(?:depend(?:s)? on|hinge(?:s)? on|contingent on)\b[^?;]{0,100}?"
    r"\b(?:whether|succeeding|achieving|obtaining|securing|receiving|closing|being approved)\b",
    re.IGNORECASE,
)
DIRECTIONAL_VERB = re.compile(
    r"^(?:offset|strengthen|threaten|undermine|weaken|improve)", re.IGNORECASE
)
FUTURE_YEAR = re.compile(
    r"\b(?:by|through|into|for|in|projected|expected|FY)\s*(?:early |mid[- ]|late |FY\s*)?(20\d{2})\b",
    re.IGNORECASE,
)
CONTEXT = re.compile(
    r",\s*(?:given|considering|despite|amid(?:st)?|particularly in light of|"
    r"especially considering|in light of)\b",
    re.IGNORECASE,
)
ATTRIBUTION = re.compile(
    r"\b(?:what (?:is|are) (?:the )?.{0,60}?(?:forecast|guidance|projection|price target)|"
    r"(?:revisions?|changes?|shift) (?:to|in) .{0,65}?(?:outlook|guidance|price targets?|projections?)|"
    r"(?:previously|formerly) (?:forecast|projected|expected))\b",
    re.IGNORECASE,
)


def _focus(part, cutoff):
    """Return the verbatim scope of a prospective ask, or an empty string for an as-of request."""
    main = CONTEXT.split(part, maxsplit=1)[0].strip()
    ask = POLITE.sub("", main)
    effect = EFFECT.search(ask)
    target = ask
    if effect:
        start = effect.start() if DIRECTIONAL_VERB.match(effect[0]) else effect.end()
        target = ask[start:].strip(" ,")
    if not target:
        target = ask
    future_year = any(int(m[1]) > int(cutoff[:4]) for m in FUTURE_YEAR.finditer(target))
    signpost = bool(PROSPECT.search(target) or future_year)
    # A past disclosure is observable, but the question can separately ask what
    # that disclosure implied for a future outcome.
    if BACKWARD_ASK.match(ask) and not (
        effect
        and signpost
        and not REPORT.search(target)
        and re.search(r"\b(?:mean|signal|imply|suggest)\b", effect[0], re.IGNORECASE)
    ):
        return ""
    if FORWARD_ASK.search(ask):
        return target
    if (
        re.match(r"^(?:what|which)\b", ask, re.IGNORECASE)
        and REPORT.search(ask)
        and not effect
        and re.search(
            r"\b(?:analysts?|management|company|bank|board)(?:[’']s|\s+(?:say|expect|forecast|guide|project))",
            ask,
            re.IGNORECASE,
        )
    ):
        return ""
    if ATTRIBUTION.search(ask):
        return ""
    if forecasting.EXPLICIT.search(ask) or signpost or CONTINGENT_EVENT.search(ask):
        return target
    if re.search(r"\b(?:mean|signal|imply|implies) for\b", ask, re.IGNORECASE):
        return target
    return ""


def obligations(question, cutoff, needs):
    """Route only obligations anchored to a prospective request in the original question."""
    scopes = []
    for part in coverage.question_parts(" ".join(question.split())):
        part = re.sub(
            r"^(?:and|also|please)\s+", "", part.strip(" ,?;"), flags=re.IGNORECASE
        )
        if not (
            coverage.START.search(part) or FORWARD_ASK.search(part)
        ) or coverage.INSTRUCTION.search(part):
            continue
        focus = _focus(part, cutoff)
        if focus:
            scopes.append((part.casefold(), focus))
    routes = {}
    for key, need in needs.items():
        anchor = " ".join(need.anchor.split()).strip(" ?,;.").casefold()
        if not anchor:
            continue
        matched = []
        for part, focus in scopes:
            target = focus.casefold()
            if anchor in target:
                matched.append(need.anchor)
            elif target in anchor or part in anchor:
                matched.append(focus)
            elif anchor in part:
                # A partial anchor may cross either edge of the requested consequence.
                start = part.index(target)
                anchor_start = part.index(anchor)
                left = max(anchor_start, start)
                right = min(anchor_start + len(anchor), start + len(target))
                if left < right:
                    overlap = focus[left - start : right - start].strip()
                    if re.search(r"\w{3,}", overlap):
                        matched.append(overlap)
        if matched:
            routes[key] = " … ".join(dict.fromkeys(matched))
    return routes
