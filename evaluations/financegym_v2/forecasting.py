"""Point-in-time decision targets and a cited policy reference for periodic rate decisions."""

import re
from datetime import date
from urllib.parse import urlsplit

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
        r"\b(?:rais(?:e|ed|es)|hikes?|increas(?:e|es|ed)|accelerat(?:e|es)|rise|rises|higher|grow|grows|strengthen|expand|upward|upside)\b",
        re.IGNORECASE,
    ),
    "lower": re.compile(
        r"\b(?:cut|cuts|lower|fall|falls|decline|declines|decrease|decreases|contract|weaken|shrink|reduce|reduces|downward|downside)\b",
        re.IGNORECASE,
    ),
    "within": re.compile(
        r"\b(?:maintain|maintained|hold|holds|stay|unchanged|unrevised|stable|flat|steady|on hold|reaffirm|reiterate)\b",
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


def main_directions(text):
    # A direction in an if-clause is an assumption, not the predicted response.
    head = (
        text.split(",", 1)[-1]
        if re.match(r"\s*(?:if|assuming|provided|unless)\b", text, re.IGNORECASE)
        and "," in text
        else re.split(
            r"\s+(?:if|unless|provided that)\s+", text, maxsplit=1, flags=re.IGNORECASE
        )[0]
    )
    # The driving variable may move in the opposite direction to the forecast target.
    head = re.split(
        r"\s+(?:because|although|even (?:if|as)|while|given that|as long as|driven by|on the back of)\s+",
        head,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    return {k for k, p in DIRECTIONS.items() if p.search(head)}


def diagnostic(task, needs, blocks):
    problems = {}
    for key, need in targets(needs).items():
        parts = blocks.get(key, [])
        if DIRECTIONAL.search(need.anchor + " " + need.question) and not any(
            main_directions(c["text"]) for c in parts
        ):
            problems[key] = [
                "Give the requested direction for this actor or measure in its answer."
            ]

    def text(key):
        return " ".join(c["text"] for c in blocks.get(key, []))

    if EXPLICIT.search(task.question) and DIRECTIONAL.search(task.question):
        base, alternative = (
            main_directions(text("base_case")),
            main_directions(text("alternative")),
        )
        if len(base) != 1:
            problems["base_case"] = [
                "Identify one primary outcome for the requested comparison. Put alternatives in their own field."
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


DECISION = re.compile(
    r"\b(?:Committee|FOMC) (?:decided|voted|agreed) to (raise|lower|maintain|keep|reduce|increase) the target range\b",
    re.IGNORECASE,
)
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
        r"(?:expects? (?:that )?it will soon be appropriate to raise|anticipates? (?:that )?(?:ongoing|further gradual) increases|(?:further gradual|ongoing) increases in the target range.{0,35}(?:appropriate|consistent))",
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
    editions = {}
    for pid, p in evidence.items():
        url = urlsplit(p.edition)
        match = re.fullmatch(
            r"/monetarypolicy/files/monetary(20\d{6})a1\.pdf", url.path
        )
        if (
            p.kind != "publisher_pdf"
            or url.scheme != "https"
            or url.netloc != "www.federalreserve.gov"
            or not match
            or p.available.replace("-", "") != match[1]
        ):
            continue
        age = (date.fromisoformat(cutoff) - date.fromisoformat(p.available)).days
        if 0 <= age <= 75:
            editions.setdefault(p.available, []).append((pid, p.text))
    if not editions:
        return None
    latest = max(editions)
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
        "guidance_witness": None,
    }
    for direction, pattern in GUIDANCE:
        _, quote = witness(pattern)
        if quote:
            return {
                **result,
                "reference": direction,
                "basis": "express forward guidance",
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
                "guidance_witness": quote,
            }
    return result
