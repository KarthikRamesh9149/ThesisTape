"""Point-in-time decision targets and a cited policy reference for periodic rate decisions."""

import re
from datetime import date
from decimal import Decimal
from itertools import pairwise
from statistics import median
from typing import NamedTuple

from . import policy_documents

EXPLICIT = re.compile(
    r"\bpredict\b|\b(?:would|do) you expect\b|\bgive a conditional direction\b|\bstate a conditional view\b|\b(?:forecast|estimate) (?:whether|the direction)\b|\bwhat (?:will|is likely to) happen\b|\bwhat (?:is|are) the (?:likely|expected) (?:consequences|effects|implications)\b|\boutlook\b|\b(?:could|might|would|will) (?:affect|alter|change|influence|mean for|drive|follow)\b|\bwhat are the implications for\b",
    re.IGNORECASE,
)
DIRECTIONAL = re.compile(
    r"\bdirection\b|\braise,? (?:maintain|hold) or cut\b|\brise or fall\b|\bhigher.{0,16}lower\b",
    re.IGNORECASE,
)
DIRECTIONS = {
    "higher": re.compile(
        r"\b(?:rais(?:e|ed|es)|hikes?|increas(?:e|es|ed)|accelerat(?:e|es)|rise|rises|higher|grow|grows|strengthen|expand|upwards?|upside|exceed(?:s)?|outpace(?:s)?|overshoot(?:s)?)\b",
        re.IGNORECASE,
    ),
    "lower": re.compile(
        r"\b(?:cut|cuts|lower|fall|falls|decline|declines|decrease|decreases|contract|weaken|shrink|reduce|reduces|downwards?|downside|undershoot(?:s)?)\b",
        re.IGNORECASE,
    ),
    "within": re.compile(
        r"\b(?:maintain|maintained|hold|holds|stay|unchanged|unrevised|stable|flat|steady|on hold|reaffirm|reiterate|keep(?:s)? (?:the |its )?(?:(?:federal funds|policy|interest|earnings|profit) )?(?:rates?|target range|guidance) (?:at|steady|unchanged|intact))\b",
        re.IGNORECASE,
    ),
}
VAGUE = re.compile(
    r"\b(?:things (?:could|may|would) change|(?:conditions|the situation) (?:could|may|might) (?:change|evolve)|in due course|only time will tell|either (?:way|direction) is possible)\b",
    re.IGNORECASE,
)


def targets(needs):
    return {
        k: n
        for k, n in needs.items()
        if EXPLICIT.search(getattr(n, "anchor", ""))
        or EXPLICIT.search(getattr(n, "question", ""))
    }


# Negating a cut leaves both a hold and an increase possible. Only an explicit
# unchanged target (including a negated change) supplies a neutral direction.
NEUTRAL = re.compile(
    r"\b(?:unlikely to|(?:will|would|should|does|is expected to) not|won['’]t|no(?: material)?|(?:do|does|did) not expect (?:the )?(?:(?:policy|target|interest) )?rates? to)\s*(?:change|move)(?:s|d)?\b",
    re.IGNORECASE,
)
NEGATED = re.compile(
    r"\b(?:no|never|not(?! only)|unlikely|unlikely to|without|cannot|can['’]t|won['’]t|[a-z]+n['’]t)\b[^,;.!?]{0,68}$",
    re.IGNORECASE,
)
# Comparatives need a baseline or an explicit call. A mere level such as
# "inflation above target" in a historical explanation is not a forecast.
COMPARATIVE = re.compile(r"\b(above|below)\b", re.IGNORECASE)
BASELINE = re.compile(
    r"^\s+(?:the |its |last |this )?(?:[\d,.]+(?:\s*(?:%|percent(?:age points?)?))?\s+)?"
    r"(?:(?:annualized|initial|first|advance|prior|previous|reported|current|earlier|last)\s+){0,3}"
    r"(?:estimate|headline|baseline|guidance|consensus|quarter|level|reading|benchmark|forecast)\b",
    re.IGNORECASE,
)
TARGETS = tuple(
    re.compile(r"\b(?:" + pattern + r")\b", re.IGNORECASE)
    for pattern in (
        r"second estimate|revised estimate|GDP(?: growth)?",
        r"(?:policy |interest |target )?rate[s]?|target range|committee|fomc",
        r"margins?|profitability",
        r"revenues?|sales",
        r"spreads?",
        r"unemployment|employment",
    )
)


def main_directions(text, target=""):
    text = re.sub(
        r"^\s*as of\s+(?:\d{4}-\d{2}-\d{2}|[A-Za-z]+\s+\d{1,2},?\s+\d{4}|\d{1,2}\s+[A-Za-z]+\s+\d{4})\s*[,;:]?\s*",
        "",
        text,
        flags=re.IGNORECASE,
    )
    # A preference explicitly distinguishes a primary call from its comparison.
    text = re.sub(
        r"(\bmore likely to\b[^.;!?]{1,200}?)\s+than (?:to\s+)?[^.;!?]+",
        r"\1",
        text,
        count=1,
        flags=re.IGNORECASE,
    )
    head = (
        text.split(",", 1)[1]
        if re.match(r"\s*(?:if|assuming|provided|unless)\b", text, re.IGNORECASE)
        and "," in text
        else re.split(
            r"\s+(?:if|unless|provided that)\s+", text, maxsplit=1, flags=re.IGNORECASE
        )[0]
    )
    clauses = re.split(
        r"\s+(?:because|although|even (?:if|as)|while|given that|as long as|as(?= the committee| policy rates?)|driven by|on the back of)\s+",
        head,
        flags=re.IGNORECASE,
    )
    focus = clauses[0]
    requested = [pattern for pattern in TARGETS if pattern.search(target)]
    if len(requested) == 1:
        wanted = requested[0]
        if not wanted.search(focus) and any(other.search(focus) for other in TARGETS):
            return set()
        focus = next((c for c in clauses if wanted.search(c)), focus)
    # An explicitly rejected hold at the end of a forecast is not a second prediction.
    focus = re.sub(
        r"\s+(?:rather than|instead of)\s+(?:leave|leaving|keep|keeping|hold|holding)\s+"
        r"(?:it|(?:the |its )?(?:policy |interest )?rates?)\s+(?:unchanged|steady|on hold)"
        r"(?=\s*[.!?]?\s*$)",
        "",
        focus,
        flags=re.IGNORECASE,
    )
    # A risk of an action cited to explain a decision is not another call.
    focus = re.sub(
        r"\b(?:risk|benefit|cost|danger)s? (?:of|from) (?:another |a |an |the )?"
        r"(?:cut|hike|increase|decrease|rise|fall)\b",
        "",
        focus,
        flags=re.IGNORECASE,
    )
    directions = set()
    sign = re.search(
        r"\b(positive|negative) (?:(?:is|remains) (?:my |our |the )?(?:base case|forecast|call)"
        r"|(?:is|was) the most likely (?:year[- ]over[- ]year )?direction)\b"
        r"|\b(?:growth|change|reading|print) (?:is (?:most )?likely to|would|will|should) be (positive|negative)\b",
        focus,
        re.IGNORECASE,
    )
    if sign and not NEGATED.search(focus[: sign.start()]):
        directions.add(
            "higher" if (sign[1] or sign[2]).casefold() == "positive" else "lower"
        )
    if NEUTRAL.search(focus):
        directions.add("within")
    for m in COMPARATIVE.finditer(focus):
        if BASELINE.match(focus[m.end() :]) and not NEGATED.search(focus[: m.start()]):
            directions.add("higher" if m[1].lower() == "above" else "lower")
    for phrase in re.split(
        r"[,;!?]|(?<!\d)\.|\.(?!\d)|\b(?:but|instead|and)\b", focus, flags=re.IGNORECASE
    ):
        for direction, pattern in DIRECTIONS.items():
            for word in pattern.finditer(phrase):
                if not NEGATED.search(phrase[: word.start()]) and not re.match(
                    r"\s+(?:is|seems|was) (?:unlikely|ruled out)\b",
                    phrase[word.end() :],
                    re.IGNORECASE,
                ):
                    directions.add(direction)
    return directions


# A trigger is a separate obligation when that is all the original question asks.
# Planner paraphrases can repeat "direction" even for this narrower request.
REVERSAL_ANCHOR = re.compile(
    r"\b(?:development|signal|trigger|event|evidence|condition|observation)\b"
    r"[^?.;]{0,85}\b(?:change|reverse|invalidate|overturn|alter|switch)\b"
    r"[^?.;]{0,35}\b(?:view|call|forecast|base case|outlook)\b",
    re.IGNORECASE,
)
CHOICES = re.compile(
    r"\b(?:above|below)\b[^.;?]{0,40}\bor\s+(?:above|below)\b", re.IGNORECASE
)
CHOICE = re.compile(
    r"\b(?:above|below|level with|in line with|equal to|unchanged from)\b",
    re.IGNORECASE,
)
QUARTER = re.compile(r"\bQ[1-4]\b", re.IGNORECASE)
BASIS = re.compile(
    r"\b(constant|current)[ -](?:currency|exchange rates?)\b", re.IGNORECASE
)
POSSESSIVE = re.compile(
    r"\b([A-Z][\w.-]*(?:\s+(?:excluding|including|and|of|the|[A-Z][\w.-]*)){0,6})(?:['’]s\b|(?<=s)['’](?=\s))"
)
SWITCH = re.compile(
    r"\b(?:would|will|could)\s+(?:switch|shift|revise|move|change|flip)\s+"
    r"(?:(?:my|our|the)\s+(?:forecast|call|view|base case|outlook)\s+)?"
    r"(?:from\s+(above|below|level with)\s+)?to\s+(above|below|level with)\b",
    re.IGNORECASE,
)
OBSERVATION = re.compile(
    r"\b(?:traffic|footfall|volumes?|orders?|shipments?|deliveries|inventories|"
    r"sales|demand|spending|revenue|costs?|margins?|prices?|inflation|payrolls?|"
    r"employment|permits?|rates?|earnings|production|capacity|backlog|guidance)\b",
    re.IGNORECASE,
)
CHANGE = re.compile(
    r"\b(?:weak(?:en\w*|er)|wors(?:e|en\w*)|further decline|declin\w*|fall\w*|fell|"
    r"contract\w*|below|miss\w*|cut\w*|drop\w*|recover\w*|rebound\w*|"
    r"ris(?:e|es|ing)|rose|improv\w*|increas\w*|strengthen\w*|"
    r"stronger|above|exceed\w*|accelerat\w*|slow\w*|stall\w*)\b",
    re.IGNORECASE,
)


class RelativeFrame(NamedTuple):
    item: str
    horizon: str
    prior: str
    actor: str
    basis: str
    measure: str
    horizon_year: str


class RelativeCall(NamedTuple):
    direction: str
    origin: str | None
    reference: str | None


def measured_subject(text):
    matches = {
        label
        for label, pattern in (
            ("revenue", r"revenues?|sales"),
            ("margin", r"margins?|profitability"),
            ("earnings", r"earnings|profit|net income"),
            ("volume", r"deliveries|shipments|units"),
        )
        if re.search(r"\b(?:" + pattern + r")\b", text, re.IGNORECASE)
    }
    return matches.pop() if len(matches) == 1 else ""


def relative_frame(needs, question=""):
    """Identify a single explicit forward-quarter comparison and its source benchmark."""
    if not any(
        REVERSAL_ANCHOR.search(getattr(n, "anchor", "")) for n in needs.values()
    ):
        return None
    frames = []
    for key, need in needs.items():
        choice = CHOICES.search(getattr(need, "anchor", ""))
        if not choice or not EXPLICIT.search(need.anchor):
            continue
        forecast = QUARTER.findall(need.anchor[: choice.start()])
        comparator = QUARTER.findall(need.anchor[choice.end() :])
        if (
            not forecast
            or not comparator
            or forecast[-1].upper() == comparator[0].upper()
        ):
            continue
        actor = POSSESSIVE.search(need.question) or POSSESSIVE.search(need.anchor)
        if not actor:
            continue
        basis = {s.lower() for s in BASIS.findall(need.anchor)}
        measure = (
            measured_subject(need.anchor)
            or measured_subject(need.question)
            or measured_subject(question)
        )
        subject = re.sub(r"^(?:Is|Are|Will|Should|Would|Could|The)\s+", "", actor[1])
        dated_horizon = re.search(
            r"\b" + forecast[-1] + r"\s+((?:19|20)\d{2})\b",
            need.anchor + " " + need.question,
            re.IGNORECASE,
        )
        frames.append(
            RelativeFrame(
                key,
                forecast[-1].upper(),
                comparator[0].upper(),
                subject,
                basis.pop() if len(basis) == 1 else "",
                measure,
                dated_horizon[1] if dated_horizon else "",
            )
        )
    return frames[0] if len(frames) == 1 else None


def relative_choice(text):
    word = text.casefold()
    return "higher" if word == "above" else "lower" if word == "below" else "within"


def relative_proof(
    text, frame, *, reversal=False, numeric_reference=None, relaxed=False
):
    """Read one actual consequence. A trigger or a different claim cannot supply its direction."""
    _, horizon, prior, actor, basis, measure, year = frame
    text = re.sub(r"^As of \d{4}-\d{2}-\d{2},?\s*", "", text, flags=re.IGNORECASE)
    source_direction = None
    if reversal:
        transition = list(SWITCH.finditer(text))
        if len(transition) != 1:
            return None
        move = transition[0]
        trigger = re.sub(
            r",\s*(?:I|we)\s*$", "", text[: move.start()], flags=re.IGNORECASE
        )
        if (
            not (
                re.match(r"^(?:if|should|provided|assuming)\b", trigger, re.IGNORECASE)
                or re.search(
                    r"\b(?:report|confirmation|evidence|disclosure) of\b",
                    trigger,
                    re.IGNORECASE,
                )
            )
            or not OBSERVATION.search(trigger)
            or not CHANGE.search(trigger)
            or VAGUE.search(trigger)
            or re.search(
                r"\b(?:watch|monitor|track)\b|\b(?:does|did|would|will) not\b",
                trigger,
                re.IGNORECASE,
            )
        ):
            return None
        if (
            measured_subject(trigger) == measure
            and measure
            and CHOICE.search(trigger)
            and prior in QUARTER.findall(trigger)
        ):
            return None
        source_direction = relative_choice(move[1]) if move[1] else None
        start = move.start(2)
        head = re.split(
            r"\s*(?:[:;]|\bbecause\b)\s*", text[start:], maxsplit=1, flags=re.IGNORECASE
        )[0]
    else:
        if SWITCH.search(text) or re.match(
            r"^(?:if|assuming|provided)\b[^,]*$", text, re.IGNORECASE
        ):
            return None
        head = re.split(
            r"\s+(?:if|unless|provided|because|although)\s+",
            text,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0]
        head = re.sub(
            r"^(?:if|assuming|provided)\b[^,]*,\s*", "", head, flags=re.IGNORECASE
        )
        if not re.search(
            r"\b(?:lean|expect\w*|project\w*|base case|forecast|call|likely|could|would|will|should|might|may)\b",
            head,
            re.IGNORECASE,
        ):
            return None
    actor_scope = head
    choices = list(CHOICE.finditer(head))
    if len(choices) != 1 or VAGUE.search(head):
        return None
    choice = choices[0]
    if NEGATED.search(head[: choice.start()]) or re.search(
        r"\b(?:unclear|uncertain|no view|no call|cannot tell|watch|monitor)\b",
        head,
        re.IGNORECASE,
    ):
        return None
    direction = relative_choice(choice[0])
    if source_direction == direction:
        return None
    suffix = head[choice.end() :].lstrip(" ,")
    quarter = re.match(
        r"(?:(?:the|its|our|my|reported|prior)\s+){0,3}(Q[1-4])\b",
        suffix,
        re.IGNORECASE,
    )
    numeric = re.match(
        r"(?:the\s+)?(\d+(?:\.\d+)?\s*(?:%|percent))", suffix, re.IGNORECASE
    )
    if not quarter or quarter[1].upper() != prior:
        same_numeric = (
            numeric and numeric_reference and numeric[1].casefold() == numeric_reference
        )
        reported = re.match(
            r"(?:(?:the|its) )?(?:reported|prior|previous) quarter\b",
            suffix,
            re.IGNORECASE,
        )
        if quarter or not relaxed or not (same_numeric or reported):
            return None
    if quarter:
        checked_suffix = suffix[: quarter.start(1)] + suffix[quarter.end(1) :]
        if any(
            q.upper() != horizon
            for q in QUARTER.findall(head[: choice.start()] + " " + checked_suffix)
        ):
            return None
    # Check the actor on the consequence side. A different company or region in
    # the "if" clause may legitimately explain the driver.
    missing_actor = actor.casefold() not in actor_scope.casefold()
    if missing_actor and (
        not relaxed
        or re.search(
            r"(?:\bfor\s+(?:the\s+)?[A-Z][a-z]|[A-Za-z]['’]s\s+Q[1-4])", actor_scope
        )
    ):
        return None
    explicit_region = re.search(
        r"(?i:\bfor|\bin)\s+(?:(?i:the)\s+)?(?!Q[1-4]\b)([A-Z][\w-]*(?:\s+(?:including|excluding|and|[A-Z][\w-]*)){0,5})",
        actor_scope,
    )
    if (
        actor
        and explicit_region
        and not actor.casefold().startswith(explicit_region[1].casefold())
    ):
        return None
    if basis and any(b.lower() != basis for b in BASIS.findall(actor_scope)):
        return None
    named_measure = measured_subject(actor_scope)
    if measure and named_measure and measure != named_measure:
        return None
    quarters = [m.group().upper() for m in QUARTER.finditer(text)]
    if any(q not in {horizon, prior} for q in quarters):
        return None
    stated_years = re.findall(
        r"\b" + horizon + r"\s+((?:19|20)\d{2})\b", text, re.IGNORECASE
    )
    if year and any(y != year for y in stated_years):
        return None
    if horizon not in quarters and not relaxed:
        return None
    percent = re.search(
        r"(?:benchmark|rate|level)(?: of| at)?\s+(\d+(?:\.\d+)?\s*(?:%|percent))",
        suffix,
        re.IGNORECASE,
    )
    explicit_reference = percent[1].casefold() if percent else None
    if (
        numeric_reference
        and explicit_reference
        and numeric_reference != explicit_reference
    ):
        return None
    return RelativeCall(direction, source_direction, explicit_reference)


POLICY_RATE = re.compile(
    r"\b(?:policy rates?|interest rates?|bank rate|federal funds rate|target range)\b",
    re.IGNORECASE,
)
STEP_ACTIONS = {
    "lower": r"cut|reduction|decrease|easing",
    "higher": r"hike|increase|rise",
}
STEP_AMOUNT = (
    r"(?:(?P<n>\d+(?:\.\d+)?)[\s-]*(?P<unit>basis[ -]points?|bps?|percentage[ -]points?|pp)"
    r"|(?P<fraction>quarter|half)[ -]point)"
)
MEETING_MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
POLICY_ACTOR = re.compile(
    r"\b(?:Fed(?:eral Reserve)?|FOMC|ECB|European Central Bank|Riksbank|Bank of England|"
    r"Bank of Canada|Bank of Japan|Reserve Bank of Australia|SNB|RBNZ)\b",
    re.IGNORECASE,
)
POLICY_ALIASES = {
    "fomc": "fed",
    "federal reserve": "fed",
    "european central bank": "ecb",
}


def policy_actors(text):
    names = (match.group().casefold() for match in POLICY_ACTOR.finditer(text))
    return {POLICY_ALIASES.get(name, name) for name in names}


def policy_step(text, direction):
    """Read a decision size in basis points, excluding the conditions and supporting facts."""
    text = re.sub(r"^\s*as of [^,]+,\s*", "", text, count=1, flags=re.IGNORECASE)
    if (
        re.match(r"\s*(?:if|assuming|provided|unless)\b", text, re.IGNORECASE)
        and "," in text
    ):
        text = text.split(",", 1)[1]
    text = re.split(
        r"\s+(?:because|if|unless|although|given that)\b",
        text,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    action = r"(?:(?:policy[ -])?rate[ -])?(?:" + STEP_ACTIONS[direction] + r")"
    after = r"\b" + action + r"\s+(?:of\s+|by\s+)?" + STEP_AMOUNT + r"\b"
    before = r"(?<![\w.+-])" + STEP_AMOUNT + r"\s+" + action + r"\b"
    hits = [
        m
        for pattern in (after, before)
        for m in re.finditer(pattern, text, re.IGNORECASE)
    ]
    if len(hits) != 1:
        return None
    match = hits[0]
    if NEGATED.search(text[: match.start()]) or re.search(
        r"\b(?:tax|budget|spending|price|production|pay)\s+$",
        text[: match.start()],
        re.IGNORECASE,
    ):
        return None
    if match["fraction"]:
        size = Decimal(25 if match["fraction"].lower() == "quarter" else 50)
    else:
        size = Decimal(match["n"]) * (
            1 if match["unit"].lower().startswith("b") else 100
        )
    if size <= 0:
        return None
    months = {
        m.lower()
        for m in re.findall(
            rf"\b({MEETING_MONTH})\b(?:\s+\d{{4}})?\s+(?:meeting|decision|announcement|cut|hike)\b",
            text,
            re.IGNORECASE,
        )
    }
    scheduled = re.match(
        rf"\s+(?:at (?:the )?|in )({MEETING_MONTH})\b",
        text[match.end() :],
        re.IGNORECASE,
    )
    if scheduled:
        months.add(scheduled[1].lower())
    return size, months, policy_actors(text)


def distinct_path(base, alternative, direction, question):
    if POLICY_RATE.search(question) and direction in STEP_ACTIONS:
        first, other = (policy_step(text, direction) for text in (base, alternative))
        if first and other:
            first_size, first_months, first_actors = first
            other_size, other_months, other_actors = other
            return (
                first_size != other_size
                and (
                    not first_months or not other_months or first_months == other_months
                )
                and (first_actors | other_actors) <= policy_actors(question)
            )
        return bool(
            re.search(
                r"\b(?:larger|smaller|faster|slower|earlier|later|steeper|shallower)\s+"
                r"(?:(?:policy[ -])?rate[ -])?(?:" + STEP_ACTIONS[direction] + r")\b",
                alternative,
                re.IGNORECASE,
            )
        )
    return bool(
        re.search(
            r"\b(?:larger|smaller|faster|slower|earlier|later|steeper|shallower|twice|half)\b",
            alternative,
            re.IGNORECASE,
        )
    )


def earnings_sign_issue(question, base):
    """EPS moving down and EPS below zero answer different questions."""
    if not re.search(
        r"\b(?:will|would you expect|do you expect|likely to|expecting)\b[^?]{0,140}"
        r"\b(?:loss per share|negative (?:adjusted |diluted )*EPS|loss on (?:an )?adjusted basis)\b",
        question,
        re.IGNORECASE,
    ):
        return False
    if not re.search(
        r"\b(?:loss(?:es)?|profit(?:able)?|positive|negative|break[- ]?even|above zero|below zero)\b",
        base,
        re.IGNORECASE,
    ):
        return True
    return not re.search(
        r"\b(?:more likely|less likely|most likely|unlikely|expect(?:s|ed)?|anticipate|favou?rs?|lean(?:s)?|base case|probably|should (?:remain|report|post|show|stay|be)|will (?:remain|report|post|show|stay|be))\b",
        base,
        re.IGNORECASE,
    )


def diagnostic(task, needs, blocks):
    problems = {}
    frame = relative_frame(needs, task.question)
    base_call = None
    if frame:
        key = frame.item
        calls = [
            relative_proof(c["text"], frame)
            for c in blocks.get(key, [])
            if CHOICE.search(c["text"])
        ]
        if len(calls) != 1 or not calls[0]:
            problems[key] = [
                "Give one explicit forward-quarter call for the named measure and its requested benchmark."
            ]
        else:
            base_call = calls[0]
        for item, requested in needs.items():
            if not REVERSAL_ANCHOR.search(
                getattr(requested, "anchor", "")
            ) or CHOICES.search(requested.anchor):
                continue
            calls = [
                relative_proof(
                    c["text"],
                    frame,
                    reversal=True,
                    numeric_reference=base_call.reference if base_call else None,
                )
                for c in blocks.get(item, [])
                if CHOICE.search(c["text"]) or SWITCH.search(c["text"])
            ]
            if (
                len(calls) != 1
                or not calls[0]
                or not base_call
                or calls[0].direction == base_call.direction
                or (
                    calls[0].origin is not None
                    and calls[0].origin != base_call.direction
                )
            ):
                problems[item] = [
                    "Tie one observable development to a changed outcome for the requested horizon, actor and benchmark."
                ]
        for field in ("base_case", "alternative"):
            listed = [
                relative_proof(
                    c["text"],
                    frame,
                    relaxed=True,
                    numeric_reference=base_call.reference if base_call else None,
                )
                for c in blocks.get(field, [])
            ]
            if (
                len(listed) != 1
                or not listed[0]
                or (
                    base_call
                    and (listed[0].direction == base_call.direction)
                    != (field == "base_case")
                )
            ):
                problems[field] = [
                    "Give one scoped outcome for the requested benchmark in this forecast field."
                ]
    for key, need in targets(needs).items():
        if frame and (
            key == frame.item
            or (REVERSAL_ANCHOR.search(need.anchor) and not CHOICES.search(need.anchor))
        ):
            continue
        parts = blocks.get(key, [])
        # A planner's phrase such as "in which direction" can refer to a different
        # transaction outcome. Numeric direction is required by a directional user
        # request; qualitative outcomes still get the full semantic review.
        numeric_request = DIRECTIONAL.search(need.anchor) or (
            DIRECTIONAL.search(need.question)
            and (
                DIRECTIONAL.search(task.question)
                or any(p.search(need.anchor) for p in TARGETS)
            )
        )
        if numeric_request and not any(
            main_directions(c["text"], need.question) for c in parts
        ):
            problems[key] = [
                "Give the requested direction for this actor or measure in its answer."
            ]

    def text(key):
        return " ".join(c["text"] for c in blocks.get(key, []))

    if (
        not frame
        and EXPLICIT.search(task.question)
        and DIRECTIONAL.search(task.question)
    ):
        base, alternative = (
            main_directions(text("base_case"), task.question),
            main_directions(text("alternative"), task.question),
        )
        if len(base) != 1:
            problems["base_case"] = [
                "Identify one primary outcome for the requested comparison. Put alternatives in their own field."
            ]
        if len(alternative) != 1:
            problems["alternative"] = [
                "Give one affirmative alternative outcome for the requested measure."
            ]
        if (
            len(base) == len(alternative) == 1
            and base == alternative
            and not distinct_path(
                text("base_case"), text("alternative"), next(iter(base)), task.question
            )
        ):
            problems["alternative"] = [
                "The alternative repeats the same direction. State a different result or clearly describe a different magnitude or path."
            ]
    if earnings_sign_issue(task.question, text("base_case")):
        problems.setdefault("base_case", []).append(
            "Answer whether the requested earnings measure is more likely below zero or not. Distinguish a fall from a loss. Name the starting period, offsetting earnings and change needed. Never treat the sign as known."
        )
    for key in ("mechanism", "horizon", "reversal"):
        if VAGUE.search(text(key)) and len(text(key).split()) < 16:
            problems[key] = [
                "Name the affected measure and the causal link, deadline or observable event."
            ]
    return problems


DECISION = policy_documents.DECISION
ACTIONS = {
    "raise": "higher",
    "increase": "higher",
    "lower": "lower",
    "reduce": "lower",
    "maintain": "within",
    "keep": "within",
}
# Strong prospective language takes priority over a backward-looking action or a vote by a dissenter.
GUIDANCE = [
    (
        "higher",
        r"(?:expects? (?:that )?it will soon be appropriate to raise|anticipates? (?:that )?ongoing increases|ongoing increases in the target range.{0,35}(?:appropriate|consistent))",
    ),
    (
        "lower",
        r"(?:expects? (?:that )?it will soon be appropriate to (?:reduce|lower)|anticipates? (?:that )?(?:ongoing|further) reductions)",
    ),
    (
        "within",
        r"(?:does not expect it will be appropriate to reduce|expects? it will be appropriate to maintain this target range until)",
    ),
]
GUIDANCE = [(direction, re.compile(p, re.IGNORECASE)) for direction, p in GUIDANCE]
WEAK_FIRMING = re.compile(
    r"some additional policy firming may be appropriate", re.IGNORECASE
)
ADJUSTMENTS = re.compile(
    r"(?:additional|further) adjustments to the target range", re.IGNORECASE
)
POLICY_QUESTION = re.compile(
    r"(?:Federal Reserve|FOMC|federal funds|target range)", re.IGNORECASE
)


def policy_reference(question, cutoff, evidence):
    """Make a transparent comparator available only for a recent, verified Fed statement."""
    if (
        not POLICY_QUESTION.search(question)
        or not re.search(
            r"\b(?:next|coming|upcoming)\b.{0,36}\b(?:meeting|decision)\b",
            question,
            re.IGNORECASE,
        )
        or not re.search(r"\b(?:rate|rates|target range)\b", question, re.IGNORECASE)
    ):
        return None
    end = date.fromisoformat(cutoff)
    editions = {}
    for pid, p in evidence.items():
        d = policy_documents.edition_day(p, end)
        if d is not None and (end - d).days <= 450:
            editions.setdefault(d.isoformat(), []).append((pid, p.text))
    if not editions:
        return None
    latest = max(editions)
    if (end - date.fromisoformat(latest)).days > 75:
        return None
    items = editions[latest]

    def witness(pattern):
        for pid, text in items:
            match = pattern.search(text)
            if match:
                return match, {"passage": pid, "quote": match[0]}
        return None, None

    decision, fact = witness(DECISION)
    if not decision:
        return None
    action = ACTIONS[decision[1].lower()]
    result = {
        "release_date": latest,
        "last_action": action,
        "last_action_witness": fact,
        "horizon": "next scheduled FOMC decision",
        "reference": "within",
        "basis": "no-change comparator",
        "actionable": False,
        "guidance_witness": None,
    }
    for direction, pattern in GUIDANCE:
        _, quote = witness(pattern)
        if quote:
            return {
                **result,
                "reference": direction,
                "basis": "express forward guidance",
                "actionable": True,
                "guidance_witness": quote,
            }
    pattern = (
        WEAK_FIRMING
        if action == "higher"
        else ADJUSTMENTS
        if action == "lower"
        else None
    )
    if pattern:
        _, quote = witness(pattern)
        if quote:
            return {
                **result,
                "reference": action,
                "basis": "continuation conditional on incoming data",
                "actionable": True,
                "guidance_witness": quote,
            }
    # Longer-horizon guidance does not by itself date the next move. Estimate its timing
    # from consecutive, dated decisions, and retain the supporting original passages.
    gradual = re.compile(
        r"(?:gradual (?:increases|adjustments)|further (?:gradual )?increases|only gradual increases|raise the target range.{0,30}gradually)",
        re.IGNORECASE,
    )
    easing = re.compile(
        r"(?:will act as appropriate to sustain the expansion|risks to the outlook|implications of global developments.{0,50}muted inflation)",
        re.IGNORECASE,
    )
    for direction, language in (("higher", gradual), ("lower", easing)):
        _, guidance = witness(language)
        if not guidance:
            continue
        series = []
        for dt in sorted(editions, reverse=True):
            decision = next(
                (
                    (pid, m)
                    for pid, text in editions[dt]
                    if (m := DECISION.search(text))
                ),
                None,
            )
            if not decision:
                continue
            at = date.fromisoformat(dt)
            if series and (series[-1][0] - at).days > 75:
                break
            pid, m = decision
            series.append((at, ACTIONS[m[1].lower()], {"passage": pid, "quote": m[0]}))
        hits = [i for i, (_, move, _) in enumerate(series) if move == direction]
        if direction == "lower" and action == "lower":
            call = "lower"
        elif len(hits) >= 2 and not any(
            move not in {direction, "within"} for _, move, _ in series[: hits[1] + 1]
        ):
            cadence = median([j - i for i, j in pairwise(hits)])
            call = direction if hits[0] + 1 >= cadence else "within"
        else:
            continue
        return {
            **result,
            "reference": call,
            "actionable": True,
            "basis": "guidance conditioned on the recent pace of decisions",
            "guidance_witness": guidance,
            "history_witnesses": [r[2] for r in series[:8]],
        }
    return result
