"""Bind the scale of each printed operand to its local text or original table header."""

import re
from dataclasses import dataclass

from scripts import verified_arithmetic as arithmetic
from scripts.paired_tools import NUMBER, numeric_text

SCALE = r"(?:trillions?|billions?|millions?|thousands?|tn|bn|mn)"
MONEY = r"(?:US\$|C\$|A\$|[€£¥$]|USD|CAD|AUD|EUR|GBP|JPY|CNY|euros?|yen|dollars?|yuan|pounds?)"
COUNT = r"(?:shares?|units?)"
RATE = r"(?:percentage points?|percent(?:age)?|%|basis points?|bps?)"
TOKEN = re.compile(
    rf"(?<![A-Za-z])(?:{SCALE}|{MONEY}|{COUNT}|{RATE})(?![A-Za-z])", re.IGNORECASE
)
ATOM = rf"(?:{SCALE}|{MONEY}|{COUNT}|{RATE})(?![A-Za-z])"
AFTER = re.compile(rf"^\s*({ATOM}(?:\s+(?:of\s+)?{ATOM})?)", re.IGNORECASE)
BEFORE = re.compile(rf"({MONEY})\s*$", re.IGNORECASE)
# A narrative mention elsewhere on the page cannot become a table-wide unit.
HEADER = re.compile(
    rf"\b(?:in|amounts? in|figures in)\s+((?:{MONEY}\s+)?{SCALE}(?:\s+(?:of\s+)?{MONEY})?)\b"
    rf"|\b((?:{MONEY}\s+)?{SCALE}(?:\s+(?:of\s+)?{MONEY})?)\s+(?:unless otherwise|except (?:per|share))",
    re.IGNORECASE,
)
POWERS = {
    k: n
    for n, words in [
        (3, ("thousand",)),
        (6, ("million", "mn")),
        (9, ("billion", "bn")),
        (12, ("trillion", "tn")),
    ]
    for k in words
}
CURRENCIES = {
    k: iso
    for iso, words in {
        "USD": ("usd", "us$"),
        "CAD": ("cad", "c$"),
        "AUD": ("aud", "a$"),
        "EUR": ("€", "eur", "euro"),
        "GBP": ("£", "gbp", "pound"),
        "JPY": ("yen", "jpy"),
        "CNY": ("cny", "yuan"),
        "$": ("$", "dollar"),
        "¥": ("¥",),
    }.items()
    for k in words
}


@dataclass(frozen=True)
class Unit:
    kind: str = ""
    power: int | None = None


def unit(text):
    power, kind = None, ""
    for m in TOKEN.finditer(text):
        word = m[0].lower().removesuffix("s")
        if word in POWERS:
            power = POWERS[word]
        elif word in CURRENCIES:
            kind = CURRENCIES[word]
        elif word in {
            "percent",
            "percentage",
            "percentage point",
            "%",
            "bp",
            "basis point",
        }:
            return Unit("rate", -2 if word in {"bp", "basis point"} else 0)
        elif word in {"share", "unit"}:
            kind = "count"
    return Unit(kind, power)


def compatible(a, b):
    return not a or not b or a == b


def page_key(p):
    return (
        p.get("edition") or p.get("url", "").split("#")[0],
        p.get("locator") or p.get("proof", {}).get("locator", ""),
    )


def input_unit(spec, passages, computed):
    if spec in computed:
        u = unit(computed[spec]["unit"])
        return Unit(u.kind, u.power if u.power is not None else 0)
    pid, _, num = spec.partition(":")
    passage = passages[pid]
    text = numeric_text(passage["text"])
    seen = set()
    page = page_key(passage)
    headers = {
        unit(m[1] or m[2])
        for p in passages.values()
        if p is passage or (page[0] and page_key(p) == page)
        for m in HEADER.finditer(p["text"])
    }
    for m in NUMBER.finditer(text):
        if m[0] != numeric_text(num):
            continue
        left, right = text[: m.start()], text[m.end() :]
        prefix, suffix = BEFORE.search(left), AFTER.match(right)
        u = unit((prefix[1] if prefix else "") + " " + (suffix[1] if suffix else ""))
        if u.kind == "rate" or u.power is not None:
            seen.add(u)
            continue
        if len(headers) > 1:
            raise ValueError("Conflicting scale declarations on the cited page")
        head = next(iter(headers), Unit())
        if not compatible(u.kind, head.kind) and not (
            u.kind == "$" and head.kind in {"USD", "CAD", "AUD"}
        ):
            raise ValueError("Operand currency conflicts with its table")
        # Per-share rows are an explicit exception to an amount table's scale.
        row_prefix = re.split(r"[.;\n]", left)[-1][-55:]
        per_share = re.search(
            r"(?:earnings|income|loss|dividend|price) per (?:common )?share[^\d]{0,20}$",
            row_prefix,
            re.IGNORECASE,
        )
        # Repeated cells indicate a tabular row. A currency symbol on such a
        # row does not establish whether the statement is in thousands or millions.
        row = text[
            text.rfind("\n", 0, m.start()) + 1 : text.find("\n", m.end())
            if "\n" in right
            else len(text)
        ]
        neighboring_cells = re.search(r"\d[),%]?\s+[$€£¥]?[ (−-]*\d", row)
        narrative = re.search(
            r"\b(?:was|were|paid|costs?|totalled|totaled|received|charged|at|of)\b",
            row_prefix,
            re.IGNORECASE,
        )
        explicit_base = bool(u.kind and narrative and not neighboring_cells)
        power = 0 if per_share or (head.power is None and explicit_base) else head.power
        seen.add(Unit(head.kind or u.kind, power))
    if len(seen) != 1:
        raise ValueError("The printed operand has an ambiguous unit or scale")
    return seen.pop()


def expression(spec, power):
    literal = spec.split(":", 1)[-1]
    return (
        literal
        if not power
        else f"({literal} {'×' if power > 0 else '÷'} {10 ** abs(power):,})"
    )


# A cash-flow reconciliation may also say "equity income, net of dividends".
# Only a dividend distribution line can establish the magnitude of a payment.
DIVIDEND_PAYMENT = re.compile(
    r"(?<!net of )(?<!of )\b(?:cash dividends(?: paid)?|dividends(?: paid)?|payments? of (?:cash )?dividends)"
    r"(?: to (?:common )?(?:shareholders|stockholders))?\s+"
    r"((?:[$€£¥]?\s*(?:\(\s*)?[−-]?\d[\d,]*(?:\.\d+)?(?:\s*\))?(?:[ \t]+|$)){1,8})",
    re.IGNORECASE,
)


def magnitude(op, passages, opened, computed):
    value, refs = arithmetic.operands(op.left, opened, computed)
    if re.search(r"\bdividends?\b", op.metric, re.IGNORECASE):
        pid, separator, literal = op.left.partition(":")
        text = (
            numeric_text(passages[pid]["text"]) if separator and pid in passages else ""
        )
        if not any(
            n[0] == numeric_text(literal)
            for row in DIVIDEND_PAYMENT.finditer(text + " ")
            for n in NUMBER.finditer(row[1].strip())
        ):
            raise ValueError(
                "Use the signed cash dividend payment from the financing statement"
            )
    source = input_unit(op.left, passages, computed)
    out = unit(op.unit)
    if not re.fullmatch(r"[\w\s/%.$¥€£()–−-]+", op.metric + op.unit) or re.search(
        r"\d", op.metric + op.unit
    ):
        raise ValueError("Give the metric and unit without a numerical assertion")
    if not compatible(source.kind, out.kind) or (
        source.power is None and out.power is not None
    ):
        raise ValueError("Requested magnitude has an incompatible or unverified unit")
    shift = (source.power or 0) - (out.power or 0)
    value = abs(value.scaleb(shift))
    return {
        "label": op.metric,
        "unit": op.unit,
        "operator": "absolute",
        "left": op.left,
        "right": None,
        "value": format(value, "f"),
        "expression": f"|{expression(op.left, shift)}|",
        "evidence_ids": refs,
    }


def checked(op, passages, opened, computed, rule):
    """Keep the original operand IDs and show every power-of-ten conversion in the formula."""
    specs = [op.left] + ([op.right] if op.right is not None else [])
    numbers = [arithmetic.operands(s, opened, computed) for s in specs]
    units = [input_unit(s, passages, computed) for s in specs]
    out = unit(op.unit)
    out_power = out.power if out.power is not None else 0
    typ = op.operator
    comparable = typ in {
        "add",
        "subtract",
        "ratio_percent",
        "change_percent",
        "spread_basis_points",
        "divide",
    }
    if comparable and len(units) == 2:
        a, b = units
        if not compatible(a.kind, b.kind) and not (
            typ == "divide" and b.kind == "count" and out.kind == a.kind
        ):
            raise ValueError(
                "Calculation operands have incompatible units or currencies"
            )
        if (a.power is None) != (b.power is None):
            raise ValueError(
                "Missing scale for an operand in a mixed-scale calculation"
            )
        if (
            a.power is None
            and b.power is None
            and all(s not in computed for s in specs)
        ):
            locations = [page_key(passages[s.partition(":")[0]]) for s in specs]
            if all(source for source, _ in locations) and locations[0] != locations[1]:
                raise ValueError(
                    "Scales are unknown across the two cited source locations"
                )
    if (
        typ == "divide"
        and len(units) == 2
        and units[0].kind
        and units[0].kind == units[1].kind
        and (out.kind or out.power is not None)
    ):
        raise ValueError("Dividing like amounts produces a dimensionless ratio")
    if typ in {"ratio_percent", "change_percent"} and (
        out.kind != "rate" or out_power != 0
    ):
        raise ValueError("Percentage result requires a percent unit")
    if typ == "spread_basis_points" and (out.kind != "rate" or out_power != -2):
        raise ValueError("A rate spread requires a basis-point output")
    if typ in {"add", "subtract", "band_lower", "band_upper", "price_before_premium"}:
        if out.power is not None and units[0].power is None:
            raise ValueError("Output scale cannot be verified")
        if not compatible(units[0].kind, out.kind):
            raise ValueError("Output unit differs from the cited operands")
    powers = [u.power or 0 for u in units]
    if typ in {"ratio_percent", "change_percent", "divide"} and len(powers) == 2:
        powers = [powers[0] - powers[1] - (out_power if typ == "divide" else 0), 0]
    elif typ == "multiply" and len(powers) == 2:
        rate_count = sum(u.kind == "rate" for u in units)
        if rate_count and (rate_count != 1 or out.kind == "rate"):
            raise ValueError(
                "Multiplying rates requires an explicit conversion to a factor"
            )
        if rate_count:
            other = next(u for u in units if u.kind != "rate")
            if not compatible(other.kind, out.kind):
                raise ValueError("Output unit differs from the amount being scaled")
        powers = [powers[0] + powers[1] - out_power - 2 * rate_count, 0]
    elif typ == "price_before_premium" and len(powers) == 2:
        if units[1].kind and units[1].kind != "rate":
            raise ValueError("Premium requires a rate")
        powers[0] -= out_power
    elif typ != "spread_basis_points":
        powers = [v - out_power for v in powers]
    if typ == "spread_basis_points" and any(u.kind != "rate" for u in units):
        raise ValueError("A spread requires two cited rates")
    if not any(powers):
        return arithmetic.checked_operation(op, opened, computed, rule)
    scaled, substitutions = {}, {}
    keys = ("LEFTVALUE", "RIGHTVALUE")
    for key, s, (amount, refs), power in zip(keys, specs, numbers, powers):
        scaled[key] = {"value": str(amount.scaleb(power)), "evidence_ids": refs}
        substitutions[key] = expression(s, power)
    converted = op.model_copy(
        update={"left": keys[0], "right": keys[1] if op.right is not None else None}
    )
    result = arithmetic.checked_operation(converted, opened, scaled, rule)
    result["left"] = op.left
    if op.right is not None:
        result["right"] = op.right
    for key, expr in substitutions.items():
        result["expression"] = result["expression"].replace(key, expr)
    return result
