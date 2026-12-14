"""Read company-wide next-quarter revenue guidance from original earnings exhibits."""

import re
from decimal import Decimal

from scripts.retrieval_archive import VisibleText

from ..evidence import clean

ISSUERS = {
    "Amazon": ("1018724", r"Amazon(?:\.com)?|AMZN"),
    "NVIDIA": ("1045810", r"NVIDIA|NVDA"),
    "Salesforce": ("1108524", r"Salesforce(?:\.com)?|CRM"),
}
ORDINALS = ("first", "second", "third", "fourth")
ORDINAL = r"(?:first|second|third|fourth)"
NAMED_QUARTER = rf"(?:{ORDINAL}[ -]quarter|Q[1-4])"
PERIOD = rf"(?P<q>{NAMED_QUARTER})\s+(?:of\s+)?(?:fiscal\s+(?:year\s+)?|FY\s*)?(?P<y>20\d{{2}}|\d{{2}})\b"
MONEY = r"\$\s*(\d[\d,]*(?:\.\d+)?)\s*(billion|million)?"
RANGE = re.compile(MONEY + r"\s*(?:to|and|[-–—])\s*" + MONEY, re.IGNORECASE)
TOLERANCE = re.compile(
    MONEY + r"\s*,?\s*(?:plus or minus|\+/-|±)\s*(\d+(?:\.\d+)?)\s*(?:percent\b|%)",
    re.IGNORECASE,
)
GUIDANCE = [
    re.compile(
        rf"{PERIOD}\s+(?:guidance\s*[:•–—-]?\s*net sales (?:are|is) expected to be|revenue guidance (?:of|to|in the range of))\s+(?:(?:between|approximately|in the range of)\s+)?",
        re.IGNORECASE,
    ),
    re.compile(
        rf"outlook for (?:the )?{PERIOD}\s+(?:is as follows\s*:\s*)?[•-]?\s*(?:quarterly )?revenue is expected to be\s+(?:between\s+)?",
        re.IGNORECASE,
    ),
]
SEGMENT = re.compile(
    r"\b(?:segment|division|gaming|data cent(?:er|re)|AWS|Amazon Web Services|Sales Cloud|subscription|international|North America|constant currency|non-GAAP|gross margin)\b",
    re.IGNORECASE,
)


def qnum(q):
    q = q.lower()
    return (
        int(q[1])
        if q.startswith("q")
        else ORDINALS.index(q.split(" ")[0].split("-")[0]) + 1
    )


def fiscal(y, q):
    return f"FY{y}Q{q}"


def billions(number, unit):
    value = Decimal(number.replace(",", ""))
    return value / 1000 if unit.casefold() == "million" else value


def report_period(issuer, text):
    lead = text[:1700]
    if not re.search(
        rf"\b(?:{ISSUERS[issuer][1]})\b", lead, re.IGNORECASE
    ) or re.search(
        r"\bpreliminary (?:(?:quarterly|financial) ){0,2}results\b", lead, re.IGNORECASE
    ):
        return None
    if issuer == "Amazon":
        match = re.search(
            rf"financial results for (?:its|the) (?P<q>{ORDINAL}) quarter ended [A-Z][a-z]+ \d{{1,2}}, (?P<y>20\d{{2}})",
            lead,
            re.IGNORECASE,
        )
    else:
        match = re.search(
            rf"\b(?P<q>{ORDINAL})[ -]quarter(?:\s+(?:and|full|the|fiscal|year|of|for)){{0,8}}\s+(?:FY\s*)?(?P<y>20\d{{2}})\b",
            lead,
            re.IGNORECASE,
        )
    return (int(match["y"]), qnum(match["q"])) if match else None


def actual_sales(issuer, q, text):
    # Read the consolidated revenue statement in the release highlights. Segment,
    # full-year and remaining performance obligation amounts can sit on adjacent lines.
    lead = text[:6500]
    period = rf"(?:{ORDINALS[q - 1]}[ -]quarter|Q{q})"
    if issuer == "Amazon":
        prefix = r"(?:^|[•.]\s*)Net sales (?:increased|decreased|rose|grew|fell)\s+(?:[\d.]+%\s+)?to\s+"
        pattern = prefix + MONEY + rf"\s+(?:in|for) (?:the )?{period}\b"
    elif issuer == "NVIDIA":
        bullet = (
            r"(?:^|[•.]\s*)(?:record\s+)?(?:quarterly\s+)?revenue (?:of|was|reached)"
        )
        dateline = rf"today reported (?:record )?revenue for the {period} ended [A-Za-z]+ \d{{1,2}}, 20\d{{2}},? of"
        pattern = rf"(?:{bullet}|{dateline})\s+{MONEY}\b"
    else:
        pattern = rf"\b{period}(?:\s+(?:fiscal\s+|FY\s*)?(?:20\d{{2}}|\d{{2}}))?\s+revenue (?:of|was)\s+{MONEY}\b"
    for m in re.finditer(pattern, lead, re.IGNORECASE):
        if m[2]:
            return {
                "actual_usd_bn": str(billions(m[1], m[2])),
                "actual_quote": m[0].lstrip("•. "),
            }
    return None


def bounds(amounts):
    low_unit = amounts[2] or amounts[4]
    high_unit = amounts[4] or amounts[2]
    if not low_unit or not high_unit:
        return None
    low, high = billions(amounts[1], low_unit), billions(amounts[3], high_unit)
    return (low, high) if 0 < low <= high else None


def target_period(match):
    year = int(match["y"])
    return fiscal(year if year >= 100 else 2000 + year, qnum(match["q"]))


def table_guidance(raw, target):
    for table in re.findall(
        rb"<table\b[^>]*>.*?</table\s*>", raw, re.IGNORECASE | re.DOTALL
    ):
        if b"guidance" not in table.lower() or re.search(
            rb"\browspan\s*=|<table\b.*?<table\b", table, re.IGNORECASE | re.DOTALL
        ):
            continue
        column = None
        for row in re.findall(
            rb"<tr\b[^>]*>(.*?)</tr\s*>", table, re.IGNORECASE | re.DOTALL
        ):
            cells = {}
            start = 0
            for attrs, body in re.findall(
                rb"<t[dh]\b([^>]*)>(.*?)</t[dh]\s*>", row, re.IGNORECASE | re.DOTALL
            ):
                span = re.search(
                    rb"""\bcolspan\s*=\s*["']?(\d+)""", attrs, re.IGNORECASE
                )
                stop = start + (int(span[1]) if span else 1)
                value = clean(" ".join(VisibleText(body).parts))
                if value:
                    cells[(start, stop)] = value
                start = stop
            if any("guidance" in v.casefold() for v in cells.values()):
                # A later heading replaces earlier column labels, even when the
                # later heading presents only an annual or a different quarter.
                found = [
                    (position, v)
                    for position, v in cells.items()
                    if (
                        header := re.fullmatch(
                            PERIOD + r"\s+guidance", v, re.IGNORECASE
                        )
                    )
                    and target_period(header) == target
                ]
                column = found[0] if len(found) == 1 else None
                continue
            if column and cells:
                position, heading = column
                first = next(iter(cells.values()))
                if (
                    re.fullmatch(
                        r"(?:total )?revenue(?:s)?(?:\s*\(\d+\))?", first, re.IGNORECASE
                    )
                    and (amounts := RANGE.fullmatch(cells.get(position, "")))
                    and (pair := bounds(amounts))
                ):
                    yield pair, f"{heading} | {first} | {cells[position]}"


def next_guidance(text, year, quarter, raw=b""):
    target = fiscal(year + (quarter == 4), quarter % 4 + 1)
    matches = {}
    for pattern in GUIDANCE:
        for header in pattern.finditer(text):
            preamble = re.split(
                r"[•;.!?]", text[max(0, header.start() - 75) : header.start()]
            )[-1]
            if SEGMENT.search(preamble):
                continue
            if target_period(header) != target:
                continue
            end = header.end()
            if amounts := RANGE.match(text, end):
                pair = bounds(amounts)
                if not pair:
                    continue
                low, high = pair
            elif amounts := TOLERANCE.match(text, end):
                if not amounts[2]:
                    continue
                mid = billions(amounts[1], amounts[2])
                radius = mid * Decimal(amounts[3]) / 100
                low, high = mid - radius, mid + radius
            else:
                continue
            if low <= 0 or high < low:
                continue
            matches.setdefault((low, high), text[header.start() : amounts.end()])
    for pair, quote in table_guidance(raw, target):
        matches.setdefault(pair, quote)
    if len(matches) != 1:
        return None
    (low, high), quote = next(iter(matches.items()))
    return {
        "target": target,
        "low_usd_bn": str(low),
        "high_usd_bn": str(high),
        "quote": quote,
    }


def read(issuer, raw):
    if issuer not in ISSUERS:
        return None
    text = clean(" ".join(VisibleText(raw).parts))
    period = report_period(issuer, text)
    if not period:
        return None
    year, quarter = period
    actual = actual_sales(issuer, quarter, text)
    return {
        "period": fiscal(year, quarter),
        "guidance": next_guidance(text, year, quarter, raw),
        **(actual or {}),
    }
