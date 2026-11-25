"""Point-in-time decision targets and a cited policy reference for periodic rate decisions."""

import re
from datetime import date
from itertools import pairwise
from statistics import median

from . import policy_documents

EXPLICIT = re.compile(
    r"\bpredict\b|\b(?:would|do) you expect\b|\bgive a conditional direction\b|\bstate a conditional view\b|\b(?:forecast|estimate) whether\b|\bwhat (?:will|is likely to) happen\b|\bwhat (?:is|are) the (?:likely|expected) (?:consequences|effects|implications)\b|\boutlook\b|\b(?:could|might|would|will) (?:affect|alter|change|influence|mean for|drive|follow)\b|\bwhat are the implications for\b",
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
        r"\b(positive|negative) (?:is|remains) (?:my |our |the )?(?:base case|forecast|call)\b"
        r"|\b(?:growth|change|reading|print) (?:is likely to|would|will|should) be (positive|negative)\b",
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


def diagnostic(task, needs, blocks):
    problems = {}
    for key, need in targets(needs).items():
        parts = blocks.get(key, [])
        if DIRECTIONAL.search(need.anchor + " " + need.question) and not any(
            main_directions(c["text"], need.question) for c in parts
        ):
            problems[key] = [
                "Give the requested direction for this actor or measure in its answer."
            ]

    def text(key):
        return " ".join(c["text"] for c in blocks.get(key, []))

    if EXPLICIT.search(task.question) and DIRECTIONAL.search(task.question):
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
        if len(base) == len(alternative) == 1 and base == alternative:
            problems["alternative"] = [
                "The alternative repeats the same direction. State a different result or clearly describe a different magnitude or path."
            ]
            if re.search(
                r"\b(?:larger|smaller|faster|slower|earlier|later|steeper|shallower|twice|half)\b",
                text("alternative"),
                re.IGNORECASE,
            ):
                del problems["alternative"]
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
