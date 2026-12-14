"""Bind the scale of each printed operand to its local text or original table header."""

import re
from dataclasses import dataclass

from scripts import verified_arithmetic as arithmetic
from scripts.paired_tools import NUMBER, numeric_text

SCALE = r"(?:trillions?|billions?|millions?|thousands?|tn|bn|mn)"
MONEY = r"(?:US\$|CA\$|AU\$|C\$|A\$|[€£¥$]|USD|CAD|AUD|EUR|GBP|JPY|CNY|euros?|yen|dollars?|yuan|pounds?)"
COUNT = r"(?:shares?|units?|vehicles?|(?:(?:EV|vehicle) )?deliver(?:y|ies))"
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
        "CAD": ("cad", "ca$", "c$"),
        "AUD": ("aud", "au$", "a$"),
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
    if text.casefold() == "dollars per unit":
        return Unit("$/unit", 0)
    power, kind = None, ""
    per_share = re.search(
        r"(?:/|\bper\s+)\s*(?:(?:diluted|basic|common|ordinary)\s+)*shares?\b",
        text,
        re.IGNORECASE,
    )
    if per_share:
        currency = unit(text[: per_share.start()])
        if currency.kind and currency.kind not in CURRENCIES.values():
            raise ValueError("Expected currency per share")
        return Unit((currency.kind or "") + "/share", currency.power)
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
        elif word == "share":
            kind = "shares"
        elif word == "vehicle" or word.startswith(("ev deliver", "vehicle deliver")):
            kind = "vehicles"
        elif word == "unit" or word.startswith("deliver"):
            kind = "count"
    return Unit(kind, power)


def compatible(a, b):
    return (
        not a
        or not b
        or a == b
        or ("count" in {a, b} and {a, b} <= {"count", "shares", "vehicles"})
    )


def page_key(p):
    return (
        p.get("edition") or p.get("url", "").split("#")[0],
        p.get("locator") or p.get("proof", {}).get("locator", ""),
    )


_DETACHED_SIGN = re.compile(rf"(?P<sign>[-+(])\s*(?:{MONEY}\s*)?$", re.IGNORECASE)
_ACCOUNTING_END = re.compile(rf"^\s*(?:{MONEY}\s*)?\)", re.IGNORECASE)


def amount_token(literal, text):
    """Unwrap an exact printed operand. Never infer currency, rate or multiplier."""
    if not 1 <= len(literal) <= 40:
        return literal
    match = re.fullmatch(
        rf"({MONEY})\s*(\d(?:[\d,.]*\d)?)\s+({SCALE})", literal, re.IGNORECASE
    )
    if not match:
        # Preserve exact punctuation and units. Never append a % to a bare number
        # or drop the multiplier from an amount quoted in scaled currency.
        suffix = re.fullmatch(
            r"(\d+(?:\.\d+)?)(?:%| (?:USD|EUR|GBP|CAD|AUD|JPY|CNY))", literal
        )
        price = re.fullmatch(rf"(?:{MONEY})\s*(\d+(?:\.\d+)?)", literal)
        if not suffix and not price:
            scaled = re.fullmatch(rf"(\d+(?:\.\d+)?) ({SCALE})", literal, re.IGNORECASE)
            if scaled and re.search(
                r"(?<![0-9.,(−-])\$\s*"
                + re.escape(literal)
                + r"(?:\b|or \d+(?:\.\d+)?%(?:increase|decrease)\b)",
                text,
            ):
                return scaled[1]
            return literal
        escaped = re.escape(literal)
        if re.search(r"[-+−(]\s*" + escaped, text):
            raise ValueError("A printed sign or parenthesis cannot be omitted")
        if not re.search(
            rf"(?<![\w.,$€£¥/%+−-]){escaped}(?![\w/%]|[.,]\d|\s*(?:{SCALE})\b)",
            text,
            re.IGNORECASE,
        ):
            return literal
        return (suffix or price)[1]
    if not re.search(r"(?<![\w.$€£¥])" + re.escape(literal) + r"(?!\w|[.,]\d)", text):
        return literal
    if re.search(r"[-+−(]\s*" + re.escape(literal), text):
        raise ValueError("A printed sign or parenthesis cannot be omitted")
    return match[2]


def printed_operands(op, opened, passages=None):
    """Resolve optional thousands separators in a complete numeric token in its named passage."""
    updates = {}
    for field in ("left", "right"):
        spec = getattr(op, field)
        if spec is None:
            continue
        pid, separator, literal = spec.partition(":")
        value = (
            amount_token(literal, opened[pid].text)
            if separator and pid in opened
            else literal
        )
        number = numeric_text(value)
        if (
            not separator
            or pid not in opened
            or not 1 <= len(literal) <= 40
            or "/" in number
            or not NUMBER.fullmatch(number)
        ):
            continue
        raw = numeric_text(opened[pid].text)
        key = number.replace(",", "")
        forms = set()
        for match in NUMBER.finditer(raw):
            if match[0].replace(",", "") != key:
                continue
            # A currency symbol can separate a sign or accounting parenthesis from
            # the digits. An unsigned operand cannot take the magnitude of that loss.
            sign = _DETACHED_SIGN.search(raw, max(0, match.start() - 30), match.start())
            if sign and (
                sign["sign"] != "(" or _ACCOUNTING_END.match(raw[match.end() :])
            ):
                raise ValueError(
                    "The operand omits a printed sign or accounting parentheses"
                )
            forms.add(match[0])
        if not forms and number.startswith("-") and passages is not None:
            # A minus can denote an accounting loss. Require the same negative
            # amount in one monetary statement cell, outside EPS and footnotes.
            from .issuer_events import statement_basis

            options = [
                m[0]
                for m in NUMBER.finditer(raw)
                if m[0].startswith("(") and m[0][1:-1].replace(",", "") == key[1:]
            ]
            if len(options) == 1 and statement_basis(
                passages[pid], options[0], passages.values()
            ):
                forms.add(options[0])
        if forms:
            # Comma grouping and ungrouped integers are the only aliases. Prefer the
            # literal the caller named; input_unit still checks all equivalent occurrences.
            printed = number if number in forms else forms.pop()
            if printed != literal:
                updates[field] = f"{pid}:{printed}"
    return op.model_copy(update=updates) if updates else op


def operating_amount(text, number):
    """Resolve a flattened sales or cost row locally, never across a share exception or a rate column."""
    if not re.fullmatch(r"\d{1,3}(?:,\d{3})+", number):
        return None
    hits = [
        m
        for m in NUMBER.finditer(text)
        if m[0].replace(",", "") == number.replace(",", "")
    ]
    if len(hits) != 1 or hits[0][0] != number:
        return None
    left, right = text[: hits[0].start()], text[hits[0].end() :]
    header = re.search(
        r"\((?:dollars in|in) (millions|billions|thousands)(?:, except (?:number of shares, which are reflected in (?:thousands|millions), and )?per-share amounts)?\):? ((?:three|six|nine|twelve|fifty.two|thirteen|quarter|year)\b.{0,100}?\bended\b.+)$",
        left,
        re.IGNORECASE,
    )
    if (
        not header
        or len(header[2]) > 1700
        or not re.search(r"(?:sales|revenues?):", header[2], re.IGNORECASE)
        and not re.search(
            r"(?:net )?(?:sales|revenue) by [a-z ]{2,38}:", header[2], re.IGNORECASE
        )
    ):
        return None
    # Stop at the end of this table, including share-based, prose and separately scaled lines.
    if (
        not re.search(r"\$ \d", header[2] + number)
        or len(re.findall(r"\b(?:19|20)\d{2}\b", header[2])) < 2
        or re.search(
            r"shares?|per[ -]share|\bEPS\b|(?:\bin |of )"
            + SCALE
            + r"|[£€¥]|\b(?:USD|CAD|AUD|CNY|EUR|GBP|units?|volumes?|employees?)\b|[AC]\$|[.]\s",
            header[2],
            re.IGNORECASE,
        )
        or re.match(
            r"\s*(?:%|percent|bp|shares?|units?|" + SCALE + r")", right, re.IGNORECASE
        )
        or re.match(r"\s*(?:£|€|¥|[AC]\$)", right)
        or not re.search(r"(?:\d,\d{3} (?:\$ )?$)", left)
        and not re.match(r" (?:\$ )?\d{1,3},\d{3}\b", right)
    ):
        return None
    return unit("$ " + header[1])


_MIXED_HEAD = re.compile(
    r"\bTable\s*\d+ [^%$€£¥]{1,180}?\bcurrent\s*dollars "
    r"((?:[A-Z][a-z]+ 20\d{2}[rp]? ){2,3})"
    r"[A-Z][a-z]+ to (?:[A-Z][a-z]+ |20\d\d |to ){2,8}"
    r"(thousands|millions|billions) of dollars % change "
)


def mixed_table_amount(text, number):
    """Read only amount cells in a dated two/three-period amount + change table."""
    head = _MIXED_HEAD.search(text)
    if (
        not head
        or text.count(" of dollars % change ") != 1
        or HEADER.search(text)
        or sum(
            m[0].replace(",", "") == number.replace(",", "")
            for m in NUMBER.finditer(text)
        )
        != 1
    ):
        return None
    periods = len(re.findall(r"20\d\d", head[1]))
    # Flattened source columns are integer amounts, then printed decimal
    # rates or explicit missing-value marks. Stop at the first irregular row.
    row = re.compile(
        r"(?:[A-Za-z][A-Za-z'-]* ){1,8}"
        rf"((?:-?\d{{1,3}}(?:,\d{{3}})* ){{{periods}}})"
        rf"(?:(?:-?\d+\.\d+|\.\.\.)(?: |$)){{{periods - 1}}}(?![0-9%$.,-])"
    )
    start = head.end()
    while line := row.match(text, start):
        if number in line[1].split():
            return unit("$ " + head[2])
        start = line.end()
    return None


def _is_calendar_day(left, number, right):
    """A complete valid narrative date cannot be the amount for this operand."""
    if not re.fullmatch(r"[1-9]|[12]\d|3[01]", number):
        return False
    month = re.search(
        r"\b(January|February|March|April|May|June|July|August|September|October|November|December) $",
        left,
    )
    year = re.match(r", ((?:19|20)\d\d)(?![\d.,]*\d)", right)
    if not month or not year:
        return False
    from datetime import datetime

    try:
        datetime.strptime(f"{month[1]} {number}, {year[1]}", "%B %d, %Y")
    except ValueError:
        return False
    return True


def input_unit(spec, passages, computed):
    if spec in computed:
        u = unit(computed[spec]["unit"])
        return Unit(u.kind, u.power if u.power is not None else 0)
    pid, _, num = spec.partition(":")
    passage = passages[pid]
    if passage.get(
        "kind"
    ) == "sec_current_report" and " per-unit segment table " in passage.get(
        "locator", ""
    ):
        from .issuer_events import volume_cells

        cells = volume_cells(passage)
        if (
            not cells
            or num not in cells[1:]
            or cells[1:].count(num) != 1
            or sum(m[0] == num for m in NUMBER.finditer(numeric_text(passage["text"])))
            != 1
        ):
            raise ValueError("Unresolved or ambiguous volume table cell")
        return (Unit("count", 3), Unit("$", 6), Unit("$/unit", 0))[
            (cells.index(num) - 1) // 2
        ]
    if passage.get("kind") == "sec_xbrl":
        # The gateway prints raw SEC units before the reporting period.
        fact = re.fullmatch(
            rf"[A-Za-z][A-Za-z0-9]* = {re.escape(num)} (USD|EUR|GBP|CAD|AUD|JPY|CNY); "
            r"(?:period \d{4}-\d{2}-\d{2} to |as of )\d{4}-\d{2}-\d{2}\. "
            r"SEC (?:10-Q|10-K) filed \d{4}-\d{2}-\d{2}\.",
            passage["text"],
        )
        if fact:
            return Unit(fact[1], 0)
    if passage.get("kind") == "sec_current_report" and " statement " in passage.get(
        "locator", ""
    ):
        from .issuer_events import statement_basis

        result = statement_basis(passage, num, passages.values())
        if not result:
            raise ValueError("Unresolved financial statement cell, unit or exception")
        return unit("$ " + result[1])
    from . import release_tables

    if release_tables.bea_basis(passage, num):
        return Unit("rate", 0)
    text = numeric_text(passage["text"])
    if passage.get("kind") == "publisher_pdf" and " of dollars % change " in text:
        amount = mixed_table_amount(text, num)
        if amount:
            return amount
        if _MIXED_HEAD.search(text):
            raise ValueError("Unresolved cell in a mixed amount and percentage table")
    if passage.get("kind") in {"wayback", "publisher_pdf"}:
        local_amount = operating_amount(text, num)
        if local_amount:
            return local_amount
    seen = set()
    page = page_key(passage)
    headers = {
        unit(m[1] or m[2])
        for p in passages.values()
        if p is passage or (page[0] and page_key(p) == page)
        for m in HEADER.finditer(p["text"])
    }
    numeric_key = numeric_text(num).replace(",", "")
    for m in NUMBER.finditer(text):
        if m[0].replace(",", "") != numeric_key:
            continue
        left, right = text[: m.start()], text[m.end() :]
        if _is_calendar_day(left, m[0], right):
            continue
        # PDF extraction can join the article to a dollar symbol and "or"
        # to its multiplier. Never read a lower-case article as Australian
        # dollars or borrow a different scale from the rest of the page.
        if (
            passage.get("kind") == "publisher_pdf"
            and re.search(r"[a-z]a\$$", left)
            and re.match(r" (?:thousand|million|billion|trillion)[a-z]", right)
        ):
            local = re.match(
                r" (thousand|million|billion|trillion)or \d+(?:\.\d+)?%"
                r"(?:increase|decrease|rise|decline|fall)\b",
                right,
            )
            if not local:
                raise ValueError("Unverified joined PDF amount and scale")
            seen.add(unit("$ " + local[1]))
            continue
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
            r"(?:\bEPS|(?:earnings|income|loss|dividend|price) per (?:(?:common|basic|ordinary|diluted) )*share)[^\d]{0,20}$",
            row_prefix,
            re.IGNORECASE,
        )
        per_share = per_share or re.match(
            r"\s*(?:(?:USD|EUR|CAD|GBP|AUD)\s*)?(?:/|per\s+)\s*(?:(?:diluted|common|basic|ordinary)\s+)*shares?\b",
            right,
            re.IGNORECASE,
        )
        # A cash bid may state the number of shares in the deal elsewhere.
        # Only the local distributive phrase can establish an individual price.
        if not per_share and prefix and u.kind in CURRENCIES.values():
            if prefix.start() and left[prefix.start() - 1].isalpha():
                raise ValueError("Unsupported currency on a per-share amount")
            # Preserve the local cash leg of a cash-and-stock exchange.
            # Never use a block value, a choice of terms, or the buyer's
            # stock price as the money delivered for each target share.
            per_share = re.search(
                r"\bper[ -]share (?:offer |equity )?(?:value|price|consideration) (?:of |was |is )?(?:[A-Z]{0,3}\$|[€£])$",
                row_prefix,
                re.IGNORECASE,
            ) or (
                re.search(
                    r"\b(?:receive|paid|get) (?:[A-Z]{0,3}\$|[€£])$",
                    row_prefix,
                    re.IGNORECASE,
                )
                and re.match(
                    r" in cash (?:and|plus) \d+(?:\.\d+)? (?:(?:common|ordinary) )?shares?"
                    r"(?: of [\w &’'()-]{1,110}?)? for each (?:ordinary |common )?share (?:of |held\b|owned\b)",
                    right,
                    re.IGNORECASE,
                )
            )
            per_share = per_share or re.match(
                r"\s+for each (?:of (?:the |its )?(?:remaining |outstanding )?(?:(?:common|ordinary) )?shares"
                r"|(?:outstanding )?(?:(?:common|ordinary) )?share)\b(?=$|[,.—;:]| (?:in|of|that|which|held|they|to|for|was|is|outstanding)\b)",
                right,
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
        explicit_count = (
            u.kind in {"count", "shares", "vehicles"} and suffix is not None
        )
        explicit_base = explicit_count or bool(
            u.kind and narrative and not neighboring_cells
        )
        power = 0 if per_share or (head.power is None and explicit_base) else head.power
        kind = head.kind or u.kind
        seen.add(Unit(kind + "/share" if per_share else kind, power))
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


def paired_percent(op, passages):
    """Check the local link between an amount and its quoted percentage."""
    pid, _, amount = op.left.partition(":")
    other, _, rate = op.right.partition(":")
    if pid != other or pid not in passages:
        return False
    text = numeric_text(passages[pid]["text"])
    pair = [m for m in NUMBER.finditer(text) if m[0] in {amount, rate}]
    if len(pair) != 2 or pair[0][0] != amount or pair[1][0] != rate:
        return False
    bridge = text[pair[0].end() : pair[1].start()]
    suffix = text[pair[1].end() :]
    scale = r"\s*(?:(?:thousand|million|billion|trillion)s?\s*)?,?\s*"
    if re.search(
        rf"\b(?:negative|minus)\s*(?:{MONEY})?\s*$",
        text[: pair[0].start()],
        re.IGNORECASE,
    ):
        return False
    # Adjacency alone is insufficient: another division or an earlier
    # period can have its own margin in the same sentence.
    # A following qualifier can assign the rate to another period or
    # business. Accept only a closed observation or an explicit plain base.
    if not re.match(
        r"\s*(?:%|percent\b)(?:\s+of (?:the |its )?(?:(?:total|net|gross|consolidated) )?"
        r"(?:sales|revenues?|turnover|income|profit|costs?|expenses?|earnings|assets?|total))?"
        r"\s*(?:[.!?;]|$)",
        suffix,
        re.IGNORECASE,
    ):
        return False
    return bool(
        re.fullmatch(
            scale
            + r"(?:(?:representing|equivalent to|at|or|with)\s+)?(?:a\s+)?(?:margin|share)(?: of)?\s+",
            bridge,
            re.IGNORECASE,
        )
        or (
            re.fullmatch(
                scale + r"(?:or|representing|equivalent to)\s+", bridge, re.IGNORECASE
            )
            and re.match(r"\s*(?:%|percent) of\b", suffix, re.IGNORECASE)
        )
    )


DOLLAR_SCENARIO = (
    "This estimate assumes the guidance uses the same dollar currency as the filing. "
)


def revenue_scenario(op, passages, units):
    """Allow an explicit same-currency scenario for a single issuer and fiscal period.

    Keep generic dollars in the guide. Nothing here proves an exchange rate or
    promotes an unqualified dollar sign to an ISO currency in the original text.
    """
    if (
        op.operator != "subtract"
        or len(units) != 2
        or units[0].kind != "$"
        or units[0].power not in {6, 9}
        or units[1] != Unit("USD", 0)
        or not all(s.partition(":")[0] in passages for s in [op.left, op.right])
        or not re.fullmatch(
            r"(?:USD (?:million|billion)|(?:million|billion) dollars)",
            op.unit,
            re.IGNORECASE,
        )
    ):
        return False
    guide = passages[op.left.split(":")[0]]
    filing = passages[op.right.split(":")[0]]
    if (
        guide.get("kind") != "wayback"
        or filing.get("kind") != "sec_xbrl"
        or not re.fullmatch(
            r"(?:RevenueFromContractWithCustomerExcludingAssessedTax|SalesRevenueNet|Revenues) = \d+ USD; period \d{4}-\d\d-\d\d to \d{4}-\d\d-\d\d\. SEC 10-Q filed \d{4}-\d\d-\d\d\.",
            filing["text"],
        )
    ):
        return False
    scope = re.fullmatch(
        r"(.{3,75}) — SEC 10-Q, fiscal (20\d\d) (first half|first nine months) revenue, (\d{4}-\d\d-\d\d to \d{4}-\d\d-\d\d), accession \d{10}-\d\d-\d{6}",
        filing.get("title", ""),
    )
    if not scope or scope[4] not in filing["text"]:
        return False
    # EDGAR often supplies the formal name, while the contemporaneous
    # release has a short trading name. Ignore punctuation in the legal
    # suffix only. Do not equate two different entities by a shared stem.
    issuer = re.fullmatch(
        r"(.{3,75}?)(?:,? (Inc|Corp|Ltd)\.?)?", scope[1], re.IGNORECASE
    )
    if not issuer:
        return False
    company, year = re.escape(issuer[1]), scope[2]
    legal = issuer[2] or "(?:Inc|Corp|Ltd)"
    period = "2" if scope[3] == "first half" else "3"
    title = guide.get("title", "")
    if not re.match(
        rf"^{company}\b(?:[,. ]+{legal}\.?)?(?: \([A-Z.]+\))? (?:reports |announces )?Q{period} (?:fiscal )?{year}\b",
        title,
        re.IGNORECASE,
    ):
        return False
    text = guide["text"]
    scope_text = title + " " + text
    # A generic dollar sign is eligible only when the source does not
    # specify a competing denomination or a narrower reporting scope.
    if re.search(
        r"\b(?:[A-Za-z]{1,3}\$|AUD|CAD|NZD|HKD|SGD|TWD|MXN|INR|EUR|GBP|JPY|CNY|"
        r"Canadian|Australian|acquisition|segment|division|subsidiary|constant currency|"
        r"pesos?|euros?|pounds?|yuan|yen|rupees?|francs?|renminbi)\b|[€£¥]",
        scope_text,
        re.IGNORECASE,
    ) or re.search(
        r"\b(?!(?:in|US|American|million|billion|thousand|trillion)\b)[a-z]+ dollars?\b",
        scope_text,
        re.IGNORECASE,
    ):
        return False
    # A labelled annual guidance line can contain a separate EBITDA range.
    # Only a single reported, unqualified revenue interval is eligible.
    bound = r"\$((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?) (million|billion)"
    summary = re.search(
        rf"(?:^|[.!?]\s+)Fiscal {year} Guidance:\s*(?:Maintained|Reaffirmed), with revenue projections ranging from {bound} to {bound}"
        r"(?: and adjusted EBITDA between \$[\d,.]+ million (?:to|and) \$[\d,.]+ million)?\.?$",
        text,
        re.IGNORECASE,
    )
    if summary:
        return bool(
            summary[2].lower() == summary[4].lower()
            and len(re.findall(r"\bguidance\b", text, re.IGNORECASE)) == 1
            and not re.search(
                r"\b(?:withdrawn|superseded|hypothetical|prior guidance|another issuer|competitor|rival)\b",
                scope_text,
                re.IGNORECASE,
            )
            and op.left.partition(":")[2] in {summary[1], summary[3]}
        )
    matched = re.search(
        rf"\b{company}\b(?: is)? (?:maintaining|maintains|reaffirms|raised|reiterates)(?: its)? fiscal {year} guidance,? (?:projecting |with |for )?(?:a )?revenue range of \$(\d+(?:\.\d+)?) (million|billion) to \$(\d+(?:\.\d+)?) (million|billion)\b",
        text,
        re.IGNORECASE,
    )
    return bool(
        matched
        and text.count("$") == 2
        and matched[2].lower() == matched[4].lower()
        and re.match(
            r"(?:\s*[.!?;]|\s*$|,?\s+and\b|\s+with (?:a |an )?(?:non-GAAP )?(?:gross|operating) margin\b)",
            text[matched.end() :],
            re.IGNORECASE,
        )
        and op.left.split(":")[1] in {matched[1], matched[3]}
    )


def _seasonal_issuer(operands, passages):
    """Identify the issuer and year for a verified prior annual less interim flow."""
    if len(operands) != 2:
        return None
    labels = []
    for spec, form, term in zip(
        operands,
        ("10-K", "10-Q"),
        ("full year", "first half|first nine months"),
        strict=True,
    ):
        p = passages.get(spec.partition(":")[0], {})
        issuer = re.match(
            r"https://www\.sec\.gov/Archives/edgar/data/(\d+)/", p.get("url", "")
        )
        scope = re.fullmatch(
            rf"Form {form}, prior fiscal (20\d\d) (?:{term}) revenue, (\d{{4}}-\d\d-\d\d) to (\d{{4}}-\d\d-\d\d)",
            p.get("locator", ""),
        )
        if (
            p.get("kind") != "sec_xbrl"
            or not issuer
            or not scope
            or f"period {scope[2]} to {scope[3]}." not in p["text"]
        ):
            return None
        labels.append(
            (
                issuer[1],
                int(scope[1]),
                scope[2],
                p["text"].partition(" = ")[0],
                scope[3],
            )
        )
    if labels[0][:4] == labels[1][:4] and labels[1][4] < labels[0][4]:
        return labels[0]


def _same_sales_basis(specs, passages, computed):
    """Extend an explicit dollar scenario only to its own filed seasonal comparison."""
    if len(specs) != 2 or not all(s in computed for s in specs):
        return False
    current, prior = (computed[s] for s in specs)
    if current.get("assumption") != DOLLAR_SCENARIO or any(
        r["operator"] != "subtract" for r in (current, prior)
    ):
        return False
    scope = _seasonal_issuer([prior["left"], prior["right"]], passages)
    if not scope:
        return False
    cik, year, _, concept, last = scope
    prior_row = passages[prior["right"].partition(":")[0]]
    duration = (
        "first half" if "first half" in prior_row["locator"] else "first nine months"
    )
    actual = passages.get(current["right"].partition(":")[0], {})
    return (
        actual.get("kind") == "sec_xbrl"
        and actual.get("url", "").startswith(
            f"https://www.sec.gov/Archives/edgar/data/{cik}/"
        )
        and actual.get("locator", "").startswith(
            f"Form 10-Q, fiscal {year + 1} {duration} revenue, "
        )
        and actual["text"].startswith(concept + " = ")
        and last == _prior_period_end(actual["text"])
    )


def _prior_period_end(raw):
    from datetime import date, timedelta

    start = re.search(r"; period (\d{4}-\d\d-\d\d) to ", raw)
    return (
        (date.fromisoformat(start[1]) - timedelta(days=1)).isoformat()
        if start
        else None
    )


def _percent_level(spec, passages, computed):
    """A percent difference is a point spread only between two known rates."""
    if spec in computed:
        return computed[spec]["operator"] in {
            "ratio_percent",
            "change_percent",
        } and computed[spec]["unit"].lower() in {"percent", "%"}
    pid, _, literal = spec.partition(":")
    text = numeric_text(passages[pid]["text"])
    hits = [
        m
        for m in NUMBER.finditer(text)
        if m[0].replace(",", "") == numeric_text(literal).replace(",", "")
    ]
    return bool(hits) and all(
        re.match(
            r"\s*(?:%|percent\b)(?![ -]*points?\b)", text[m.end() :], re.IGNORECASE
        )
        for m in hits
    )


def checked(op, passages, opened, computed, rule):
    """Keep the original operand IDs and show every power-of-ten conversion in the formula."""
    specs = [op.left] + ([op.right] if op.right is not None else [])
    numbers = [arithmetic.operands(s, opened, computed) for s in specs]
    units = [input_unit(s, passages, computed) for s in specs]
    scenario = revenue_scenario(op, passages, units)
    if scenario:
        units[1] = Unit("$", 0)
    # Carry explicit USD through the prior-year subtraction. Mixing this with
    # generic dollars is conditional on the same issuer and adjacent fiscal years.
    if (
        op.operator == "subtract"
        and units == [Unit("USD", 0), Unit("USD", 0)]
        and op.unit.lower() in {"million dollars", "billion dollars"}
        and _seasonal_issuer(specs, passages)
    ):
        op = op.model_copy(update={"unit": "USD " + op.unit.lower().split()[0]})
    elif (
        op.operator in {"subtract", "change_percent"}
        and [u.kind for u in units] == ["$", "USD"]
        and _same_sales_basis(specs, passages, computed)
    ):
        units[1] = Unit("$", units[1].power)
    out = unit(op.unit)
    # Preserve an explicitly printed generic dollar unit. A requested ISO
    # expansion is not evidence for that currency. No currency conversion.
    if (
        op.operator in {"add", "subtract"}
        and out.kind == "USD"
        and all(u.kind == "$" and u.power is not None for u in units)
    ):
        generic = re.sub(r"\bUSD\b", "dollars", op.unit, flags=re.IGNORECASE)
        generic = re.sub(
            r"^dollars (million|billion|thousand|trillion)s?$",
            r"\1 dollars",
            generic,
            flags=re.IGNORECASE,
        )
        if unit(generic) == Unit("$", out.power):
            op = op.model_copy(update={"unit": generic})
            out = unit(generic)
    # A raw subtraction of two percentage levels and a relative percent
    # change have different meanings. Canonicalise before the writer and
    # reviewer see a result. A rate less a point adjustment stays a level.
    if (
        op.operator == "subtract"
        and op.unit.lower().strip() in {"%", "percent"}
        and units == [Unit("rate", 0), Unit("rate", 0)]
        and all(_percent_level(s, passages, computed) for s in specs)
    ):
        op = op.model_copy(update={"unit": "percentage points"})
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
    by_percent = (
        typ == "divide"
        and len(units) == 2
        and units[0].kind in CURRENCIES.values()
        and units[1].kind == "rate"
    )
    if by_percent:
        # A directly printed amount and percentage imply a same-unit base.
        # A point change, spread or basis-point quote is not such a percentage.
        if (
            units[0].power is None
            or units[0].kind != out.kind
            or units[1].power != 0
            or numbers[1][0] == 0
            or not paired_percent(op, passages)
        ):
            raise ValueError(
                "Use a paired amount and nonzero percentage in the same currency"
            )
    elif comparable and len(units) == 2:
        a, b = units
        per_share = (
            typ == "divide" and b.kind == "shares" and a.kind in CURRENCIES.values()
        )
        if per_share and (out.kind != a.kind + "/share" or out.power not in {None, 0}):
            raise ValueError(
                "Dividing money by shares requires the same currency per share"
            )
        if not compatible(a.kind, b.kind) and not (
            per_share or (typ == "divide" and b.kind == "count" and out.kind == a.kind)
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
    if by_percent:
        powers = [powers[0] - out_power, -2]
    elif typ in {"ratio_percent", "change_percent", "divide"} and len(powers) == 2:
        powers = [powers[0] - powers[1] - (out_power if typ == "divide" else 0), 0]
    elif typ == "multiply" and len(units) == 2 and Unit("$/unit", 0) in units:
        from .issuer_events import volume_cells

        change = computed.get(op.left, {})
        pid, _, literal = op.right.partition(":")
        cells = volume_cells(passages.get(pid, {}))
        if (
            not cells
            or change.get("operator") != "subtract"
            or change.get("evidence_ids") != [pid]
            or out != Unit("$", 6)
            or (change["left"], change["right"], literal, change["unit"])
            not in {
                (
                    pid + ":" + cells[1],
                    pid + ":" + cells[2],
                    cells[6],
                    "thousand units",
                ),
                (
                    pid + ":" + cells[6],
                    pid + ":" + cells[5],
                    cells[1],
                    "dollars per unit",
                ),
            }
        ):
            raise ValueError("Use one reported volume row for both effects")
        powers = [sum(powers) - out_power, 0]
    elif typ == "multiply" and len(powers) == 2:
        rate_count = sum(u.kind == "rate" for u in units)
        if rate_count and (rate_count != 1 or out.kind == "rate"):
            raise ValueError(
                "Multiplying rates requires an explicit conversion to a factor"
            )
        if not rate_count and all(u.kind for u in units):
            raise ValueError(
                "Multiplication requires a dimensionless factor or verified rate"
            )
        if (
            not rate_count
            and any(u.kind for u in units)
            and not compatible(next(u.kind for u in units if u.kind), out.kind)
        ):
            raise ValueError(
                "Multiplication cannot change the amount's currency or unit"
            )
        if rate_count:
            other = next(u for u in units if u.kind != "rate")
            if not compatible(other.kind, out.kind):
                raise ValueError("Output unit differs from the amount being scaled")
        powers = [powers[0] + powers[1] - out_power - 2 * rate_count, 0]
    elif typ == "price_before_premium" and len(powers) == 2:
        if units[1].kind != "rate":
            raise ValueError("Premium requires a rate")
        if (
            units[0].kind
            and out.kind
            and units[0].kind.split("/")[0] != out.kind.split("/")[0]
        ):
            raise ValueError("A premium calculation cannot change the printed currency")
        if numbers[1][0].scaleb(powers[1]) <= -100:
            raise ValueError("Premium implies a nonpositive price factor")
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
    if scenario:
        result["assumption"] = DOLLAR_SCENARIO
        result["label"] = "Same dollar currency assumed for " + result["label"]
    result["left"] = op.left
    if op.right is not None:
        result["right"] = op.right
    for key, expr in substitutions.items():
        result["expression"] = result["expression"].replace(key, expr)
    return result
