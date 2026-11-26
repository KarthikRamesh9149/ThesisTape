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
    r"\b(?:(?:affect|alter|impact|inform|signal|suggest|strengthen|threaten|weaken|mean|depend|counter)"
    r"(?:s|ing)?|(?:chang|driv|influenc|(?:re)?shap|undermin|improv|mitigat|redefin|determin)"
    r"(?:e|es|ing)|imply|implies|implying|offset|offsets|offsetting)\b\s*",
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
    r"^(?:counter|offset|strengthen|threaten|undermin|weaken|improv|driv|mitigat)",
    re.IGNORECASE,
)
FUTURE_YEAR = re.compile(
    r"\b(?:by|through|into|for|in|projected|expected|FY)\s*(?:early |mid[- ]|late |FY\s*)?(20\d{2})\b",
    re.IGNORECASE,
)
CONTEXT = re.compile(
    r",\s*(?:(?:particularly|especially)\s+)?(?:given|considering|despite|amid(?:st)?|"
    r"in light of|following|specifically contrasting)\b|\s+despite\b|(?<!\ba)(?<!\bif)\s+given\s+(?:its|their|the|last|recent)\b",
    re.IGNORECASE,
)
ATTRIBUTION = re.compile(
    r"\b(?:what (?:is|are) (?:the )?.{0,60}?(?:forecast|guidance|projection|price target)|"
    r"(?:revisions?|changes?|shift) (?:to|in) .{0,65}?(?:outlook|guidance|price targets?|projections?)|"
    r"(?:previously|formerly) (?:forecast|projected|expected))\b",
    re.IGNORECASE,
)
REPORTED_ITEM = re.compile(
    r"^(?:what|which)\b[^,;?]{0,65}\b(?:(?:did|does|have|has)\b"
    r"[^,;?]{0,55}\b(?:report(?:ed)?|disclos(?:e|ed)|list(?:ed)?|identif(?:y|ied)|"
    r"flag(?:ged)?|cit(?:e|ed)|announc(?:e|ed))|"
    r"(?:were|was|are|is|have been|has been)\s+(?:(?:previously|already)\s+)?"
    r"(?:reported|disclosed|listed|identified|flagged|cited|announced|forecast|projected))\b",
    re.IGNORECASE,
)
PROSPECTIVE_VERB = re.compile(
    r"\b(?:likely|unlikely|poised|expected|set)\s+to\s+(?:\w+ly\s+)?$",
    re.IGNORECASE,
)
EVENT_EXPOSURE = re.compile(
    r"\b(?:risk|threat|possibility|chance) of\b|\b(?:recession|downgrade|default|execution|integration) risks?\b"
    r"|\b(?:resulting|potential|prospective)\s+(?:\w+\s+){0,2}(?:risks?|shifts?|changes?)\b"
    r"|\bwhat (?:\w+ )?risks?\b.{0,125}\b(?:pose|create|present|monitor|materialize)\w*\b"
    r"|\bpath to\b.{0,20}\b(?:IPO|listing|approval|closing|completion|break.?even|profitability)\b"
    r"|\bposition(?:s|ing|ed)?\s+(?:\S+\s+){0,5}to\s+\w+"
    r"|\btrajectory\b.{0,80}\b(?:toward|towards|terminal|future|next)\b",
    re.IGNORECASE,
)
PASSIVE_EFFECT = re.compile(
    r"\bbe (?:\w+ly )?(?:affected|impacted|influenced|altered|shaped|changed|driven) by\b",
    re.IGNORECASE,
)
PROJECTED_NOUN = re.compile(
    r"^(?:what|which) (?:is|are) (?:the |an? )?(?P<target>(?:projected|prospective|"
    r"possible|potential|likely|expected|anticipated)\s+.+)$",
    re.IGNORECASE,
)
MODAL_EFFECT = re.compile(
    r"^what (?:effect|impact|influence)s? (?:will|would|could|might|may) .+? have on (?P<outcome>.+)$",
    re.IGNORECASE,
)
EFFECT_ON = re.compile(
    r"^(?:\w+\s+){1,4}(?:impact|effect|implication|consequence)s? (?:of|from) .+?\s+"
    r"(?:on|for) (?P<outcome>.+)$",
    re.IGNORECASE,
)
EVENT_DRIVERS = re.compile(
    r"\b(?:drivers?|conditions?|catalysts?|prospects?) (?:for|of) (?:an? )?"
    r"(?P<event>(?:potential|possible|proposed)\s+.+)$",
    re.IGNORECASE,
)
LATER_EFFECT = re.compile(
    r"\b(?:subsequent|resulting|prospective) (?:effects?|impacts?|implications?|consequences?) (?:on|for)\b",
    re.IGNORECASE,
)
PROSPECTIVE_PATH = re.compile(
    r"\b(?:trajectory|trajectories|runway|headroom|valuation ceiling|valuation floor)\b"
    r"|\bas (?:it|they|the (?:company|firm|industry)) transitions? (?:into|toward)\b",
    re.IGNORECASE,
)
CURRENT = re.compile(
    r"\b(?:current|observed|historical|previous|past|realized|reported)(?:\s+\w+){0,2}\s+$",
    re.IGNORECASE,
)
COMPARISON = re.compile(
    r"\b(?:reflect|represent|align with|reconcile with|compare (?:with|to))\b",
    re.IGNORECASE,
)
YEAR_END = re.compile(
    r"\b(?:for the remainder of|(?:by|through|until|into) (?:the end of|year[- ]end)) (20\d{2})\b",
    re.IGNORECASE,
)
CALENDAR_INTERVAL = re.compile(
    r"\b(?:by|through|until|into|during|for) (?:the )?"
    r"(?P<period>first half|second half|first quarter|second quarter|third quarter|"
    r"fourth quarter|H[12]|Q[1-4])(?: of)? (?P<year>20\d{2})\b",
    re.IGNORECASE,
)
CALENDAR_END = {
    "first half": "06-30",
    "h1": "06-30",
    "second half": "12-31",
    "h2": "12-31",
    "first quarter": "03-31",
    "q1": "03-31",
    "second quarter": "06-30",
    "q2": "06-30",
    "third quarter": "09-30",
    "q3": "09-30",
    "fourth quarter": "12-31",
    "q4": "12-31",
}
DECISION = re.compile(
    r"\b(?:terminal rate (?:projections?|path)|timeline (?:for|to) (?:achiev(?:e|ing)|reach(?:ing)?|meet(?:ing)?)|"
    r"risk[- ]reward (?:assessment|profile|trade[- ]?off)|risks? to (?:this |its |the )?(?:growth |earnings )?trajectory)\b"
    r"|\bto (?:achieve|attain|meet|deliver|reach) (?:\w+ ){0,3}(?:projected|target|objective)\b"
    r"|\b(?:sufficient|enough) [^,;?]{1,50}? to (?:narrow|fund|repay|complete|finance|support)\b"
    r"|^under (?:what|which)\b.{0,45}\bconditions?\b.{0,100}\b(?:likely to|will|would|could|might)\b",
    re.IGNORECASE,
)
BENCHMARK = re.compile(
    r"\s+(?:relative to|versus|compared (?:with|to)|against)\s+[^,;?]+", re.IGNORECASE
)
ATTRIBUTED_OUTLOOK = re.compile(
    r"\b(?:according to|as (?:(?:previously|originally) )?(?:estimated|forecast|projected|guided|reported) by)\b",
    re.IGNORECASE,
)


def _nominal_target(ask):
    # A projected measure is itself the object of the question. A nominal
    # "effect of X on Y" has a separate driver that stays in the full question.
    if match := PROJECTED_NOUN.match(ask):
        target = match["target"]
        if effect := EFFECT_ON.match(target):
            return effect["outcome"]
        return target
    if match := EVENT_DRIVERS.search(ask):
        return match["event"]
    if match := LATER_EFFECT.search(ask):
        return ask[match.start() :]
    return ""


def _focus(part, cutoff):
    """Return the verbatim scope of a prospective ask, or an empty string for an as-of request."""
    # A parenthetical can interrupt the subject and predicate. A trailing
    # qualifier can be removed only after the question's main verb resumes.
    resumed = next(
        (m.end() for m in re.finditer(r",\s*", part) if EFFECT.match(part, m.end())), 0
    )
    trailing = CONTEXT.search(part, resumed)
    main = (part[: trailing.start()] if trailing else part).strip()
    ask = POLITE.sub("", main)
    effect = EFFECT.search(ask, max(0, resumed - (len(main) - len(ask))))
    if effect and effect[0].strip().casefold() in {
        "change",
        "changes",
        "impact",
        "impacts",
    }:
        # In "will the price change affect demand?" the second word is the predicate.
        effect = EFFECT.match(ask, effect.end()) or effect
    target = ask
    forward = FORWARD_ASK.match(ask)
    passive = PASSIVE_EFFECT.search(ask)
    if passive and forward:
        target = ask[forward.end() : passive.start()].strip()
    elif effect:
        start = effect.start() if DIRECTIONAL_VERB.match(effect[0]) else effect.end()
        target = ask[start:].strip(" ,")
        if effect[0].strip().casefold().startswith(("mitigate", "offset")):
            # A past revision can be the basis for a future offset. The caller
            # keeps that premise separately, alongside the original question.
            past_basis = re.search(
                r"\s+of\s+[^,;?]{0,70}\b(?:revision|announcement|downgrade|restatement)\b",
                target,
                re.IGNORECASE,
            )
            if past_basis:
                target = target[: past_basis.start()]
    if not target:
        target = ask
    future_year = any(int(m[1]) > int(cutoff[:4]) for m in FUTURE_YEAR.finditer(target))
    calendar_end = any(f"{m[1]}-12-31" > cutoff for m in YEAR_END.finditer(target))
    later_period = any(
        m["year"] + "-" + CALENDAR_END[m["period"].casefold()] > cutoff
        for m in CALENDAR_INTERVAL.finditer(target)
    )
    signpost = bool(
        PROSPECT.search(target) or future_year or calendar_end or later_period
    )
    # A past disclosure is observable, but the question can separately ask what
    # that disclosure implied for a future outcome.
    if BACKWARD_ASK.match(ask) and not (
        effect
        and signpost
        and not REPORT.search(target)
        and re.search(r"\b(?:mean|signal|imply|suggest)\b", effect[0], re.IGNORECASE)
    ):
        return ""
    reported = REPORTED_ITEM.search(ask)
    if reported and not (effect and effect.start() >= reported.end() and signpost):
        return ""
    attributed = ATTRIBUTED_OUTLOOK.search(ask)
    if attributed and (not effect or attributed.start() >= effect.start()):
        # An attributed forecast can be a dated fact. A question can also ask
        # for the consequences of an explicitly proposed change using that source.
        if not (
            forward
            and effect
            and re.search(
                r"\b(?:propos(?:al|ed)|planned|hypothetical|potential|possible|if)\b",
                ask[: effect.start()],
                re.IGNORECASE,
            )
        ):
            return ""
        target = ATTRIBUTED_OUTLOOK.split(target, maxsplit=1)[0].rstrip(" ,")
    if nominal := MODAL_EFFECT.match(ask):
        return nominal["outcome"]
    if forward:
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
    attribution = ATTRIBUTION.search(ask)
    if attribution and (not effect or attribution.start() >= effect.start()):
        return ""
    comparison = COMPARISON.search(ask)
    if (
        comparison
        and not effect
        and REPORT.search(ask[: comparison.start()])
        and (
            REPORT.search(ask[comparison.end() :])
            or re.search(r"\b(?:ahead of|heading into)\b", ask, re.IGNORECASE)
        )
    ):
        return ""
    if nominal := _nominal_target(ask):
        return nominal
    if DECISION.search(target):
        return target
    if effect and (
        any(
            not CURRENT.search(target[: m.start()])
            for m in PROSPECTIVE_PATH.finditer(target)
        )
        or effect[0].strip().casefold().startswith("threaten")
        or re.match(r"^(?:what|which)\s+(?:\w+\s+){0,2}risks?\b", ask, re.IGNORECASE)
    ):
        return target
    if (
        effect and PROSPECTIVE_VERB.search(ask[: effect.start()])
    ) or EVENT_EXPOSURE.search(target):
        return target
    if forecasting.EXPLICIT.search(ask) or signpost or CONTINGENT_EVENT.search(ask):
        return target
    if re.search(r"\b(?:mean|signal|imply|implies) for\b", ask, re.IGNORECASE):
        return target
    return ""


def _echoed_target(focus, followup):
    """A driver-only anchor can own a consequence repeated in its planner question."""
    # Compare only original text. An LLM paraphrase cannot introduce a new target.
    options = [focus, *re.split(r"\s+(?:and|or)\s+", focus, flags=re.IGNORECASE)]
    found = []
    for option in options:
        phrase = re.sub(
            r"^(?:its|their|the)\s+", "", option, flags=re.IGNORECASE
        ).strip(" ,")
        if len(phrase.split()) >= 2 and re.search(
            r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", followup, re.IGNORECASE
        ):
            if option == focus:
                return [phrase]
            found.append(phrase)
    return found


def obligations(question, cutoff, needs):
    """Route only obligations anchored to a prospective request in the original question."""
    scopes = []
    normalized = " ".join(question.split())
    cursor = 0
    attributed = False
    for raw in coverage.question_parts(normalized):
        cursor = normalized.index(raw, cursor) + len(raw)
        part = re.sub(
            r"^(?:and|also|please)\s+", "", raw.strip(" ,?;"), flags=re.IGNORECASE
        )
        if not (
            coverage.START.search(part) or FORWARD_ASK.search(part)
        ) or coverage.INSTRUCTION.search(part):
            attributed = bool(
                ATTRIBUTED_OUTLOOK.match(part)
                and normalized[cursor:].lstrip().startswith(",")
            )
            continue
        if attributed:
            attributed = False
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
                end = target.index(anchor) + len(anchor)
                comparator = BENCHMARK.match(focus, end)
                matched.append(
                    focus[end - len(anchor) : comparator.end()]
                    if comparator
                    else need.anchor
                )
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
                elif anchor_start + len(anchor) <= start:
                    matched.extend(_echoed_target(focus, getattr(need, "question", "")))
        if matched:
            routes[key] = " … ".join(dict.fromkeys(matched))
    return routes
