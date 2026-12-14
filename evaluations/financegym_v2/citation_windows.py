"""Corroborate a reported movement embedded in an interpretation, without editing its text."""

import re
from calendar import month_name
from decimal import Decimal

from evaluations.financegym_v2 import table_claims

_MONTH = "(?:" + "|".join(month_name[1:]) + ")"
_PERCENT = r"\d+(?:\.\d+)?%"
_SPLIT = r"(?<=[.!?;])\s+"
_UNIT = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)? (?:million|billion|thousand) ([a-z]+)"


def interpreted_change(pid, literal, source, quotes, before, after, question):
    """Require an original, unique, locally dated quotation for both magnitudes."""
    if not re.fullmatch(_PERCENT, literal) or source.count(literal) != 1:
        return False
    if any(q not in source for q in quotes):
        return False
    periods = re.findall(rf"\b({_MONTH}) ((?:19|20)\d{{2}})\b", question)
    if len(periods) != 1:
        return False
    month, year = periods[0]
    left = re.split(_SPLIT, before)[-1]
    right = re.split(_SPLIT, after)[0]
    if re.search(
        r"\b(?:if|unless|forecast|might|would|assuming|never|not|no)\b",
        left,
        re.IGNORECASE,
    ):
        return False
    if left.endswith("(") and right.startswith(")"):
        if not table_claims.parenthetical_change(
            pid, literal, source, quotes, before, after
        ):
            return False
        # Attribute the previous absolute change and the resulting level to
        # the same metric, scope, adjustment basis and month in a single quote.
        clause = re.split(r", (?:while |whereas )?|^Separately, ", left)[-1]
        label = re.fullmatch(
            rf"{month} (trend|seasonally adjusted|unadjusted) ([a-z]+)"
            rf"(?: (?:in|across) all ([a-z]+))? (rose|fell|increased|decreased)"
            rf" by \{{\{{{pid}\|({_UNIT})\}}\}} \(",
            clause,
        )
        end = re.match(rf"\) to \{{\{{{pid}\|({_UNIT})\}}\}}(?:[.,]|$)", right)
        if not label or not end:
            return False
        basis, subject, group, verb, amount, unit = label.groups()
        if subject != unit or unit != end[2] or amount.split()[1] != end[1].split()[1]:
            return False
        verb = {"rose": "increased", "fell": "decreased"}.get(verb, verb)
        population = re.escape(group) if group else r"[a-z]+"
        sentence = re.compile(
            rf"In {basis} terms, in {month} {year}, monthly {subject}"
            rf"(?: worked| recorded| sold| shipped)? in all {population} {verb} by "
            + re.escape(f"{amount} ({literal}) to {end[1]}.")
        )
        hits = list(sentence.finditer(source))
        return (
            len(hits) == 1
            and not re.search(r"[A-Za-z] +$", source[: hits[0].start()])
            and any(hits[0][0] in q for q in quotes)
        )

    # A monthly comparison may cite consecutive clauses in separate windows.
    # Never infer that a table cell in parentheses denotes a prose decline.
    lead = re.fullmatch(
        rf"([A-Za-z]+) (spending|sales|revenue|imports|exports) fell "
        rf"\{{\{{{pid}\|({_PERCENT})\}}\}} in {month} versus a ",
        left,
    )
    if not lead or not re.match(rf" fall in total {lead[2]}(?=[,.]|$)", right):
        return False
    first = (
        f"{lead[1].lower()} {lead[2]} values, fell by {lead[3]} during {month} {year}"
    )
    magnitude = Decimal(literal[:-1]) - Decimal(lead[3][:-1])
    if not magnitude:
        return False
    adjective = "greater" if magnitude > 0 else "smaller"
    metric = "spend" if lead[2] == "spending" else lead[2]
    second = f"As total {metric} showed a {adjective} fall during the month ({literal})"
    if source.count(lead[3]) != 1:
        return False
    return (
        all(any(phrase in q for q in quotes) for phrase in (first, second))
        and source.count(first) == 1
        and bool(
            re.search(
                r"(?:^|(?<=[.!?]) |\bknown as )"
                + re.escape(first)
                + rf"(?:, and by {_PERCENT} over the year)?\. "
                + re.escape(second)
                + r"(?=[,.])",
                source,
            )
        )
    )
