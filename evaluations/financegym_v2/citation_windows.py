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


def _amount_periods(text):
    # A table can begin with another year or month. Use the two latest
    # level columns before the printed amounts, excluding % change labels.
    scope = text.partition("millions of dollars % change")[0]
    if scope == text:
        return ()
    date_cell = rf"\b({_MONTH} (?:19|20)\d{{2}})[rp]?\b"
    # The first consecutive run contains the level dates. Further dates
    # may occur in separate headings such as 'January to February 2024'.
    run = re.search(rf"{date_cell}(?:\s+{date_cell})+", scope)
    return tuple(re.findall(date_cell, run[0])[-2:]) if run else ()


def calculation_rows(paragraph, passages, calculations, cutoff):
    """Attach the actual input rows when the same PDF repeats a pair of amounts.

    Never search for a replacement value. Both operands must already occur
    together in one cited quote. Retain that quote and add the page used by
    Python so the reviewer can check the source, header and arithmetic.
    """
    from scripts import research_desk_agent as core

    from . import calculations as arithmetic
    from . import operand_units

    used = {m[3] for m in core.MARK.finditer(paragraph.text) if m[3] in calculations}
    present = {r.passage for r in paragraph.citations}
    absent = {pid for k in used for pid in calculations[k]["evidence_ids"]} - present
    if not absent or len(absent) > 2:
        return []
    pairs = set()
    for key in arithmetic.dependencies(used, calculations):
        calc = calculations[key]
        operands = [
            s.partition(":") for s in (calc.get("left"), calc.get("right")) if s
        ]
        touched = {s[0] for s in operands} & absent
        if touched:
            if (
                len(operands) != 2
                or len(touched) != 1
                or operands[0][0] != operands[1][0]
            ):
                return []
            pairs.add((operands[0][0], tuple(sorted({s[2] for s in operands}))))
    if len(pairs) > 4 or {item[0] for item in pairs} != absent:
        return []
    refs = []
    for pid, literals in sorted(pairs):
        source = passages.get(pid, {})
        if (
            source.get("kind") != "publisher_pdf"
            or not source.get("edition")
            or not re.fullmatch(r"p\. \d+", source.get("locator", ""))
            or not source.get("available")
            or source["available"] > cutoff
            or len(literals) != 2
            or not all(
                re.fullmatch(r"(?:\d{3,}|\d{1,3}(?:,\d{3})+)", s) for s in literals
            )
        ):
            return []
        body = core.clean(source["text"])
        # A repeated number in another row is ambiguous even if the scale matches.
        spans = []
        for literal in literals:
            hits = [
                m.span() for m in operand_units.NUMBER.finditer(body) if m[0] == literal
            ]
            if len(hits) != 1 or not core.literal_in(literal, body):
                return []
            spans.extend(hits)
        (start, _), (_, stop) = sorted(spans)
        periods = _amount_periods(body[:start])
        if not periods or stop - start > 75:
            return []
        matched = False
        for ref in paragraph.citations:
            old = passages.get(ref.passage, {})
            if not re.fullmatch(r"p\. \d+", old.get("locator", "")) or any(
                old.get(k) != source[k] for k in ("kind", "edition", "available")
            ):
                continue
            quote = core.clean(ref.quote)
            if not (
                quote in core.clean(old["text"])
                and body[start:stop] in quote
                and all(core.literal_in(s, quote) for s in literals)
                and _amount_periods(core.clean(old["text"]).partition(quote)[0])
                == periods
            ):
                continue
            try:
                basis = {
                    operand_units.input_unit(f"{p}:{s}", passages, {})
                    for s in literals
                    for p in (pid, ref.passage)
                }
            except (KeyError, ValueError):
                continue
            if len(basis) == 1 and all(
                u.kind in operand_units.CURRENCIES.values() and u.power is not None
                for u in basis
            ):
                matched = True
                break
        if not matched:
            return []
        # Keep the nearby row label and period headings, within the reference contract.
        end = min(len(body), stop + 28)
        refs.append(core.Ref(passage=pid, quote=body[max(0, end - 240) : end]))
    return refs
