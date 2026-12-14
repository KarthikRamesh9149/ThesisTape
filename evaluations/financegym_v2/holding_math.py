"""Apply a hypothetical share holding only to verified fixed stock terms."""

import re
from datetime import date, datetime
from decimal import Decimal, localcontext

# The arithmetic planner can propose eight operations and one repair of eight.
# Isolate derived scenario identifiers so appended operations cannot renumber a claim.
ACQUIRER_SHARES = "C17"
REFERENCE_VALUE = "C18"
NAME = r"[A-Z][A-Za-z&.-]{1,25}(?: [A-Z][A-Za-z&.-]{1,25}){0,4}"
HOLDER = re.compile(
    rf"\b(?:holder of|holding of|holding|owning|owns) ([1-9]\d{{0,2}}(?:,\d{{3}}){{1,3}}|[1-9]\d{{0,11}}) ({NAME}) (?:common )?shares\b"
)
RECIPIENT = re.compile(rf"\b[Hh]ow many ({NAME}) (?:common )?shares\b")
AMT = r"([0-9]{1,5}(?:\.\d{1,6})?)"
CURRENCY = {
    "US$": "USD",
    "C$": "CAD",
    "A$": "AUD",
    "$": "dollars",
    "€": "EUR",
    "£": "GBP",
}


def _names(name, text):
    """Only accept an unambiguous corporate short name on a page also naming the legal entity."""
    parts = name.split()
    names = [re.escape(name)]
    if (
        len(parts) > 1
        and len(parts[0]) >= 4
        and re.search(rf"\b{re.escape(name)}\b", text)
    ):
        names.append(re.escape(parts[0]))
    return "(?:" + "|".join(names) + ")"


def derive(question, cutoff, passages):
    """Supply no operator taking a general number out of a question or model text."""
    holders = HOLDER.findall(question)
    recipients = RECIPIENT.findall(question)
    if (
        len(holders) != 1
        or len(recipients) != 1
        or not re.search(
            r"\b(?:merger|merge|acquisition|all-stock|takeover)\b",
            question,
            re.IGNORECASE,
        )
        or re.search(
            r"\b(?:convertible|preferred|options?|ADRs?|warrants?|restricted stock|stock split)\b",
            question,
            re.IGNORECASE,
        )
    ):
        return {}
    count, old = holders[0]
    new = recipients[0]
    if old.split()[0].lower() == new.split()[0].lower():
        return {}
    quantity = Decimal(count.replace(",", ""))
    found = {}
    conflicting = False
    for pid, p in passages.items():
        if (
            not p.get("available")
            or not p.get("url", "").startswith("https://")
            or p.get("kind")
            not in {"wayback", "publisher_pdf", "sec_filing", "sec_current_report"}
        ):
            continue
        if date.fromisoformat(p["available"]) > date.fromisoformat(cutoff):
            continue
        text = p["text"]
        a, b = _names(old, text), _names(new, text)
        pattern = rf"\b{a} shareholders (?:will|would) receive (?:a )?fixed exchange ratio of {AMT} shares of {b} (?:common stock|stock) (?:for (?:each|every)|per) share of {a} (?:common stock|stock)\b"
        if not re.search(rf"\b{re.escape(old)}\b", text) or not re.search(
            rf"\b{re.escape(new)}\b", text
        ):
            continue
        if re.search(
            r"\b(?:formerly|no longer|superseded|prior proposal|amended|revis(?:ed|ion)|cancelled|terminated|hypothetical|not true|rumour|rumored|variable ratio)\b",
            text,
            re.IGNORECASE,
        ):
            if "exchange ratio" in text:
                conflicting = True
            continue
        for m in re.finditer(pattern, text):
            if Decimal(m[1]) <= 0:
                return {}
            found.setdefault(Decimal(m[1]), []).append((pid, m[1], m[0], a, b))
    if len(found) != 1 or conflicting:
        return {}
    ratio, entries = next(iter(found.items()))
    prices = {}
    for pid, _, _, a, b in entries:
        # The valuation must be the announced reference for one TARGET share,
        # not a later acquirer quote, a premium or a newly assumed market price.
        text = passages[pid]["text"]
        price = rf"(?:\ball-stock transaction valued at (?:US\$|C\$|A\$|[$€£])\d[\d,.]* (?:million|billion), or |\b{a} is valued at (?:approximately )?)(US\$|C\$|A\$|[$€£]){AMT} per share,? based on {b}['’]s closing price on ([A-Z][a-z]+ [0-9]{{1,2}}, 20\d\d)\b"
        for m in re.finditer(price, text):
            try:
                day = datetime.strptime(m[3], "%B %d, %Y").date()
            except ValueError:
                continue
            if (
                day <= date.fromisoformat(passages[pid]["available"])
                and Decimal(m[2]) > 0
            ):
                prices.setdefault((m[1], Decimal(m[2]), day), []).append(
                    (pid, m[2], m[0])
                )
    with localcontext() as ctx:
        ctx.prec = 32
        shares = quantity * ratio
        # A legal entitlement to a fractional share or a cash distribution requires other terms.
        if shares != shares.to_integral_value():
            return {}

        def result(pid, value, quoted, unit, amount, name):
            return {
                "left": "task:" + count,
                "right": pid + ":" + value,
                "expression": count + " (assumed holding) × " + value,
                "value": format(amount, "f"),
                "evidence_ids": [pid],
                "unit": unit,
                "operator": "multiply",
                "label": name,
                "holding": count,
                "terms": quoted,
            }

        pid, source, witness, *_ = entries[0]
        calcs = {
            ACQUIRER_SHARES: result(
                pid,
                source,
                witness,
                "shares",
                shares.to_integral_value(),
                "New shares if the transaction closes",
            )
        }
        if len(prices) == 1:
            (symbol, price, _), terms = next(iter(prices.items()))
            pid, source, witness = terms[0]
            calcs[REFERENCE_VALUE] = result(
                pid,
                source,
                witness,
                CURRENCY[symbol],
                quantity * price,
                "Approximate value at the announcement reference price",
            )
        return calcs


def bind(claim, question, calculations):
    """Trace the hypothetical count and the exact priced term before independent review."""
    for key in (ACQUIRER_SHARES, REFERENCE_VALUE):
        calc = calculations.get(key, {})
        if not calc.get("holding") or "{{" + key + "}}" not in claim.text:
            continue
        expected = "{{Q|" + calc["holding"] + "}}"
        if (
            claim.mode != "conditional"
            or expected not in claim.text
            or not any(
                count == calc["holding"] for count, _ in HOLDER.findall(question)
            )
        ):
            raise ValueError(
                "State the question's exact holding as a condition before using the exchange scenario"
            )
        if not any(
            c.passage == calc["evidence_ids"][0] and calc["terms"] in c.quote
            for c in claim.citations
        ):
            raise ValueError(
                "Quote the original exchange or value terms in full on the same claim"
            )
        end = claim.text.index("{{" + key + "}}") + len("{{" + key + "}}")
        if key == ACQUIRER_SHARES and not re.match(
            rf" (?:{NAME} )?(?:common )?shares\b", claim.text[end:]
        ):
            raise ValueError("Report the exchange entitlement in shares")
        if key == REFERENCE_VALUE and not re.search(
            r"\b(?:approximately|about|around|roughly|approximate)\b",
            claim.text,
            re.IGNORECASE,
        ):
            raise ValueError(
                "The value uses a rounded reference price. Mark it approximate."
            )
