"""Bind an explicit observation to its local figure, even inside mixed comparisons.

Only contradict an attribution when every cited occurrence disagrees. Projections,
unlabelled columns and implicit inferences still require the semantic reviewer.
"""

import re
from decimal import Decimal

from scripts import research_desk_agent as core

from . import stats_nz


class ChangeConflict(ValueError):
    """Every matching observation in the cited text contradicts this attribution."""

    def __init__(self, field, pid, value):
        self.field = field
        super().__init__(
            f"{field.title()} conflicts with the cited change for {pid}|{value}. "
            "Check the local measure, direction and comparison period against the source."
        )


_AMOUNT = re.compile(
    r"(?:[A-Z]{3}\s*)?[$£€¥]?[+−-]?\d[\d,]*(?:\.\d+)?"
    r"(?:\s*(?:%|per[ -]?cent|percentage points?|basis points?|bps?|thousand|million|billion|trillion))?",
    re.IGNORECASE,
)
_BREAK = re.compile(
    r"(?<=[.!?;])\s+|,\s+as\s+|\b(?:while|whereas|but|and|versus|although)\s+",
    re.IGNORECASE,
)
_HEDGE = re.compile(
    r"\b(?:if|whether|could|would|might|should|not|never|neither|without|"
    r"assuming|forecast|projected|hypothetical)\b",
    re.IGNORECASE,
)
_UP = r"up|rose|risen|grew|grown|increased|lifted|raised|hiked|gained|climbed|expanded|(?:increase|rise|hike|gain) of"
_DOWN = r"down|fell|fallen|declined|decreased|lost|contracted|lowered|cut|reduced|dropped|(?:decline|fall|decrease|drop|reduction) of"
# Only a directly governed change, not any movement elsewhere in the sentence.
_CHANGE = re.compile(
    rf"\b(?:(?P<up>{_UP})|{_DOWN})"
    r"(?:\s+(?:the |its )?(?:OCR|(?:\w+ ){0,4}(?:rates?|target range)))?"
    r"(?:\s+(?:by|of))?(?:\s+(?:nearly|about|approximately|roughly|almost))?\s*$",
    re.IGNORECASE,
)
_NOUN = re.compile(
    r"^s?\s+(?:(?P<up>increase|rise|hike|gain)|decline|fall|decrease|cut|drop|reduction)\b",
    re.IGNORECASE,
)
_BASIS = {
    "annual": r"yoy|y/y|year[ -](?:over|on|to)[ -]year|from (?:a|one) year ago|from (?:the )?same (?:quarter|month) (?:of (?:the )?previous|last) year",
    "quarterly": r"qoq|q/q|quarter[ -](?:over|on|to)[ -]quarter|from (?:the )?(?:previous|prior) quarter",
    "monthly": r"mom|m/m|month[ -](?:over|on|to)[ -]month|from (?:the )?(?:previous|prior) month",
}
_BASIS_RIGHT = {
    name: re.compile(rf"^\s*(?:{pat})\b", re.IGNORECASE) for name, pat in _BASIS.items()
}
_BASIS_LEFT = {
    name: re.compile(
        rf"\b(?:{pat}|{name}(?= (?:CPI|inflation|growth|change)\b))\b", re.IGNORECASE
    )
    for name, pat in _BASIS.items()
}
_SERIES = {
    "revenue": re.compile(
        r"\b(product|services?|total|group)\s+revenues?\b", re.IGNORECASE
    ),
    "margin": re.compile(
        r"\b(gross|operating|net)(?: (?:income|profit))? margins?\b", re.IGNORECASE
    ),
    "payroll": re.compile(
        r"\b(private|public)(?:[ -]sector)? payrolls?\b", re.IGNORECASE
    ),
    "retail": re.compile(r"\bsales (volumes?|values?)\b", re.IGNORECASE),
}

_RETAIL_DROP = re.compile(
    r"\b(?P<subject>(?:retail )?sales (?P<measure>volumes|values)) "
    r"(?:fell|declined|decreased|dropped)(?: by)? "
    r"\{\{(?P<pid>P[1-9]\d*)\|-?(?P<amount>\d+\.\d%)\}\}",
    re.IGNORECASE,
)


def bind_declines(text, mode, witnesses, passages):
    """Keep a verified negative sign inside the binding and avoid double negation."""
    if mode != "fact":
        return text

    def replace(m):
        pid = m["pid"]
        source = passages.get(pid, {})
        if source.get("kind") != stats_nz.KIND:
            return m[0]
        amount = "-" + m["amount"]
        row = "sales " + m["measure"].lower() + " " + amount
        if not any(row in quote.lower() for quote in witnesses.get(pid, ())):
            return m[0]
        return m["subject"] + " changed by {{" + pid + "|" + amount + "}}"

    return _RETAIL_DROP.sub(replace, text)


def context(left, right):
    left = _BREAK.split(left[-160:])[-1]
    right = re.sub(
        r"^\s*(?:%|(?:percentage points?|basis points?|bps?|per[ -]?cent)\b)",
        "",
        right[:80],
        flags=re.IGNORECASE,
    )
    hints = {}
    if not _HEDGE.search(left):
        move = _CHANGE.search(left) or _NOUN.search(right)
        if move:
            hints["direction"] = "up" if move["up"] else "down"
    bases = [name for name, pat in _BASIS_RIGHT.items() if pat.search(right)]
    if not bases:
        bases = [name for name, pat in _BASIS_LEFT.items() if pat.search(left)]
    if len(bases) == 1:
        hints["basis"] = bases[0]
    for family, pat in _SERIES.items():
        names = {m[1].lower().removesuffix("s") for m in pat.finditer(left)}
        if len(names) == 1:
            name = names.pop()
            hints[family] = "total" if name == "group" else name
    return hints


def cited_contexts(value, quotes, passage):
    pattern = re.compile(
        (r"(?<![\d−-])(?<!\d[.,])" if value[0].isdigit() else "")
        + re.escape(value)
        + (r"(?!\d|[.,]\d)" if value[-1].isdigit() else "")
    )
    original = core.clean(passage.get("text", ""))
    # Recover a missing row label only at the exact location of a cited quote.
    # An unrelated number elsewhere in the same document grants no support.
    for quote in quotes:
        text = original if original and quote in original else quote
        hits = list(pattern.finditer(quote))
        if not hits:
            continue
        for span in re.finditer(re.escape(quote), text):
            for match in hits:
                start = span.start() + match.start()
                end = span.start() + match.end()
                if not pattern.match(text, start):
                    continue
                found = context(text[max(0, start - 160) : start], text[end : end + 80])
                if passage.get("kind") == stats_nz.KIND and re.fullmatch(
                    r"-?\d+\.\d+%?", value
                ):
                    # Stats NZ publishes changes rather than index levels in these extracts.
                    number = Decimal(value.rstrip("%"))
                    found["direction"] = (
                        "down" if number < 0 else "up" if number > 0 else "flat"
                    )
                    if "Retail sales volumes" in text:
                        found["basis"] = "quarterly"
                yield found


def attributed_change(value, quotes, prefix, rising):
    """Match a single explicit 'X% increase in Y' to a claim about Y.

    A prior verb can refer to a different amount in the same sentence.
    Require a unique quoted occurrence and the same subject next to the
    author's verb. An unrecognised construction gets no override.
    """
    if not re.fullmatch(r"\d+(?:\.\d+)?%", value):
        return False
    hits = [
        quote[m.end() :]
        for quote in quotes
        for m in re.finditer(r"(?<![\d.,−-])" + re.escape(value), quote)
    ]
    if len(hits) != 1:
        return False
    phrase = re.match(
        r" (increase|rise|decline|decrease|drop|fall) in "
        r"(capacity|volume|shipments|output|orders|production|traffic|sales|demand|revenue)\b",
        hits[0],
        re.IGNORECASE,
    )
    if not phrase or (phrase[1].lower() in {"increase", "rise"}) != rising:
        return False
    return bool(
        re.search(
            r"\b"
            + re.escape(phrase[2])
            + r"(?:, measured in [a-z ]{2,55},)? (?:rose|grew|increased|climbed|declined|decreased|fell)(?: by)? $",
            prefix,
            re.IGNORECASE,
        )
    )


def verify(text, witnesses, passages):
    for marker in core.MARK.finditer(text):
        pid, value, _ = marker.groups()
        if pid not in witnesses or not _AMOUNT.fullmatch(value):
            continue
        claimed = context(text[: marker.start()], text[marker.end() :])
        if not claimed:
            continue
        conflict = None
        for support in cited_contexts(value, witnesses[pid], passages.get(pid, {})):
            conflict = next(
                (k for k, attr in claimed.items() if support.get(k, attr) != attr), None
            )
            if conflict is None:
                break
        else:
            if conflict is not None:
                raise ChangeConflict(conflict, pid, value)
