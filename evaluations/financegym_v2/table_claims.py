"""Bind numerical claims to the specific printed unit, report period and data column."""

import re
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from scripts import research_desk_agent as core

from . import coverage
from .evidence import clean

CURRENCY = r"(?:(?:U\.?S\.?|United States|Canadian|Australian)\s+dollars?|US\$|C\$|A\$|USD|CAD|AUD|EUR|GBP|JPY|CNY|RMB|dollars?|yen|yuan|euros?|pounds?(?: sterling)?|\$|€|£|¥)"
SCALE = r"(?:billions?|millions?|trillions?|thousands?)"
NUMBER_CELL = r"[+−-]?\d+(?:,\d{3})*(?:\.\d+)?"

COUNT_UNIT = r"(?:EVs?|vehicles?|trucks?|cars?|aircraft|airplanes?|machines?|devices?|handsets?|bus(?:es)?|ships?)"
PRODUCT_COUNT = re.compile(rf"\b(?P<model>[A-Z][\w-]*)\s+(?P<unit>{COUNT_UNIT})\b")
POSITIVE_ENUMERATION = re.compile(
    r"\b(?:(?:this|that|the) (?:number|count|volume|total) (?:includes?|included|"
    r"comprises?|comprised)|(?:we|they|the company) (?:delivered|shipped|sold))\b",
    re.IGNORECASE,
)
ACCOUNTING_CONTEXT = re.compile(
    r"[$€£¥%|]|\b(?:table|loss(?:es)?|deficit|net (?:income|loss)|"
    r"decreas\w*|declin\w*|fell|fewer|negative|minus|shortfall|adjustment|returns?|"
    r"cancellations?|dollars?|revenue|expenses?|costs?|charges?|impairments?|"
    r"earnings|profits?|USD|CAD|AUD|EUR|GBP|JPY|CNY|percent\w*|millions?|billions?|"
    r"thousands?|bps|basis points?)\b",
    re.IGNORECASE,
)


def check_rounded_threshold(text, witnesses, passages):
    """A rounded headline can describe a quarter without defining a precise hurdle."""
    for mark in core.MARK.finditer(text):
        pid, value = mark[1], mark[2]
        if pid not in witnesses or pid not in passages:
            continue
        if not re.search(
            r"\b(?:above|below|exceed(?:s|ing)?|surpass(?:es|ing)?|higher than|lower than|"
            r"more than|less than|at least|at most) (?:the )?(?:reported )?$",
            text[: mark.start()],
            re.IGNORECASE,
        ):
            continue
        amount = re.fullmatch(
            r"([€£$])(\d{1,12}\.\d{1,2}) billion", value, re.IGNORECASE
        )
        if not amount:
            continue
        src = passages[pid]
        if not src.get("edition") or not src.get("locator"):
            continue
        headline = re.compile(
            r"\b(net bookings|new orders|net sales|total sales|net income|revenue|revenues|"
            r"operating income|operating profit|gross profit) in (Q[1-4]) of "
            + re.escape(value)
            + r"(?![a-z])",
            re.IGNORECASE,
        )
        hits = {
            m.groups() for quote in witnesses[pid] for m in headline.finditer(quote)
        }
        if len(hits) != 1:
            continue
        metric, quarter = hits.pop()
        currency = {"€": "euros", "£": "pounds", "$": "dollars"}[amount[1]]
        table = re.compile(
            rf"\bmillions of {currency}\b(?: unless otherwise indicated)?\)? "
            rf"Q[1-4] 20\d\d {quarter} (20\d\d) (?!Q[1-4]\b)"
            rf".{{0,420}}?\b{re.escape(metric)}\d? [\d,]+ (\d{{1,3}}(?:,\d{{3}}){{1,4}})"
            rf"(?![\d,.]| \d)",
            re.IGNORECASE,
        )
        # Only compare the indicated column from the very same printed page.
        # Different publishers, dates and contradictory rows are not interchangeable.
        matches = {
            m.groups()
            for row in passages.values()
            if all(
                row.get(k) == src.get(k)
                for k in ("edition", "locator", "available", "publisher")
            )
            for m in table.finditer(clean(row["text"]))
        }
        if len(matches) != 1:
            continue
        year, cell = matches.pop()
        if not re.search(rf"\b{quarter} {year}\b", src["text"], re.IGNORECASE):
            continue
        baseline = Decimal(cell.replace(",", "")) / 1000
        rounded = Decimal(amount[2])
        if (
            baseline != rounded
            and baseline.quantize(rounded, rounding=ROUND_HALF_UP) == rounded
        ):
            raise ValueError(
                "Rounded headline used as a hard forecast threshold. Compare with the "
                "previous quarter in words or cite the more precise table row and its units."
            )


def positive_currency_comparison(literal, source, quotes, before):
    """Allow a separately labelled positive rate only in explicit paired prose."""
    if not re.fullmatch(r"\d+(?:\.\d+)?% ex-FX", literal):
        return False
    # Keep parentheses that can mean a decrease or accounting negative.
    # Require the direction and both figures in one uninterrupted citation.
    pair = re.compile(
        r"\b(?:up|grew|increased|rose)(?: by)? \d+(?:\.\d+)?% \("
        + re.escape(literal)
        + r"\)",
        re.IGNORECASE,
    )
    hits = list(pair.finditer(source))
    if len(hits) != 1 or source.count(literal) != 1:
        return False
    hit = hits[0]
    if not any(hit[0] in q for q in quotes):
        return False
    adverse = (
        r"\b(?:no|not|never|down|fell|decreased|declined|dropped|minus|negative|loss)\b"
    )
    if re.search(
        adverse, source[max(0, hit.start() - 40) : hit.start()], re.IGNORECASE
    ):
        return False
    return not re.search(
        r"\b(?:down|fell|decreased|declined|dropped|minus|negative|loss)\b",
        re.split(r"(?<=[.!?])\s+", before)[-1],
        re.IGNORECASE,
    )


def cites_only_parenthesized_rates(literal, source, quotes):
    """A shortened quote must not detach a signed rate from its sign or percent sign."""
    if not re.fullmatch(r"\d[\d,.]*", literal):
        return False
    pattern = r"\(\s*(" + re.escape(literal) + r")\s*(?:%|percent)\s*\)"
    enclosed = {m.start(1) for m in re.finditer(pattern, source, re.IGNORECASE)}
    if not enclosed:
        return False
    token = r"(?<![\d,.])" + re.escape(literal) + r"(?!\d|[.,]\d)"
    covered = {
        span.start() + hit.start()
        for quote in quotes
        for span in re.finditer(re.escape(quote), source)
        for hit in re.finditer(token, quote)
    }
    return bool(covered) and covered <= enclosed


def parenthetical_change(pid, literal, source, quotes, before, after):
    """Match percentage magnitudes explicitly named in prose, never an accounting row."""
    if not re.fullmatch(r"\d+(?:\.\d+)?%", literal) or source.count(literal) != 1:
        return False
    # A parenthesised rate describes the preceding absolute movement only if
    # both amounts and the direction are attached to the same printed clause.
    if before.endswith("(") and after.startswith(")"):
        lead = re.search(
            r"\b(increased|decreased|rose|fell|declined) by \{\{"
            + re.escape(pid)
            + r"\|(\d[\d,.]* (?:million|billion|thousand) [A-Za-z]+)\}\} \($",
            before,
            re.IGNORECASE,
        )
        if not lead or re.search(
            r"\b(?:not|never|no)\b",
            before[max(0, lead.start() - 16) : lead.start()],
            re.IGNORECASE,
        ):
            return False
        verb = {"rose": "increased", "fell": "decreased", "declined": "decreased"}.get(
            lead[1].lower(), lead[1].lower()
        )
        exact = verb + " by " + lead[2] + " (" + literal + ")"
        if not any(exact in q for q in quotes):
            return False
        original = next(s for s in re.split(r"(?<=[.!?;])\s+", source) if exact in s)
        stated = (
            re.split(r"(?<=[.!?;])\s+", before)[-1]
            + " "
            + re.split(r"(?<=[.!?;])\s+", after)[0]
        )
        period = r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December|(?:19|20)\d\d)\b"
        basis = r"\b(?:trend|(?:not )?seasonally adjusted|unadjusted)\b"
        for pattern in (period, basis):
            reported = set(re.findall(pattern, original.lower(), re.IGNORECASE))
            claimed = set(re.findall(pattern, stated.lower(), re.IGNORECASE))
            if not claimed <= reported or (pattern == basis and claimed != reported):
                return False
        return not re.search(
            r"\b(?:not|never) " + re.escape(exact), source, re.IGNORECASE
        )
    # For a standalone rate require the same measure and direction, with a
    # matching reported period. Do not infer a sign from parentheses alone.
    label = re.match(
        r" (fall|decline|decrease) in (total (?:spending|sales|revenue|exports|imports))(?=[,.]|$)",
        after,
        re.IGNORECASE,
    )
    if not label or not re.search(r"\b(?:the|a) $", before, re.IGNORECASE):
        return False
    period = re.split(r"(?<=[.!?;])\s+", before)[-1]
    if not re.search(r"\bmonth on month\b", period, re.IGNORECASE) or re.search(
        r"\b(?:not|never|no|annual|quarter|year|loss)\b", period, re.IGNORECASE
    ):
        return False
    metric = re.escape(label[2].lower()).replace("spending", "spend(?:ing)?")
    pattern = re.compile(
        r"\b"
        + metric
        + r" showed a (?:greater |smaller )?"
        + label[1]
        + r" during the month \("
        + re.escape(literal)
        + r"\)",
        re.IGNORECASE,
    )
    hit = pattern.search(source)
    return bool(
        hit
        and any(hit[0] in quote for quote in quotes)
        and not re.search(
            r"\b(?:not|never|no)\b",
            source[max(0, hit.start() - 18) : hit.start()],
            re.IGNORECASE,
        )
    )


def product_count_in_prose(literal, source, quotes, before, after):
    """Distinguish a named product's parenthetical delivery count from an accounting sign."""
    if not re.fullmatch(r"(?:[1-9]\d{0,2}(?:,\d{3})+|[1-9]\d*)", literal):
        return False
    # Multiple occurrences leave the original sign or the product identity ambiguous.
    hits = list(
        re.finditer(r"(?<![\d,.])" + re.escape(literal) + r"(?!\d|[,.]\d)", source)
    )
    if len(hits) != 1:
        return False
    lo, hi = hits[0].span()
    if source[lo - 1 : lo] != "(" or source[hi : hi + 1] != ")":
        return False
    sentence = re.split(r"[.!?;:\n]\s*", source[: lo - 1])[-1]
    products = list(PRODUCT_COUNT.finditer(sentence))
    cue = POSITIVE_ENUMERATION.search(sentence)
    if not products or not cue:
        return False
    product = products[-1]
    if sentence[product.end() :].strip() or cue.end() >= product.start():
        return False
    if not re.search(
        r"\b(?:number of|delivered|shipped|sold)\b",
        sentence[: product.start()],
        re.IGNORECASE,
    ):
        return False
    if ACCOUNTING_CONTEXT.search(sentence[cue.end() :]) or re.match(
        r"\s*(?:%|[$€£¥]|percent|million|billion|thousand|bps|basis points?)",
        source[hi + 1 :],
        re.IGNORECASE,
    ):
        return False
    product_quote = source[lo - 1 - len(sentence) + product.start() : hi + 1]
    if not any(product_quote in q for q in quotes):
        return False
    # Bind the named model in the same claim clause as this marker. A nearby value
    # belonging to another product cannot assign the count to that product.
    split = r"[.;:!?]|,\s|\b(?:while|whereas|but|and)\b|\{\{[^{}]+\}\}"
    left = re.split(split, before, flags=re.IGNORECASE)[-1]
    right = re.split(split, after, maxsplit=1, flags=re.IGNORECASE)[0]
    display = (left[-110:] + " " + right[:65]).strip()

    def singular_unit(m):
        return m["unit"].lower().replace("buses", "bus").removesuffix("s")

    local_names = list(PRODUCT_COUNT.finditer(display))
    if len(local_names) != 1:
        return False
    named = local_names[0]
    maker = re.search(r"\b([A-Z][\w-]*)\s+$", display[: named.start()])
    prose_lead = {"if", "unless", "the", "each", "new", "assuming"}
    if (
        maker
        and maker[1].casefold() not in prose_lead
        and not re.search(
            r"\b" + re.escape(maker[1]) + r"\s+$", sentence[: product.start()]
        )
    ):
        return False
    return (
        product["model"].casefold() == named["model"].casefold()
        and singular_unit(product) == singular_unit(named)
        and not ACCOUNTING_CONTEXT.search(display)
        and not (before.rstrip().endswith("(") and after.lstrip().startswith(")"))
    )


FLAT_MONEY_HEADER = re.compile(
    rf"\(\s*(?P<basis>{CURRENCY}\s+in\s+{SCALE})\b[^()]{{0,75}}\)", re.IGNORECASE
)


def header_basis(quote):
    if re.match(r"Table\s*\d+", quote, re.IGNORECASE) and quote.casefold().endswith(
        "% change"
    ):
        return "percent"
    flat = FLAT_MONEY_HEADER.fullmatch(quote)
    return flat["basis"] if flat else quote


MONTH_NAME = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
MONTH_PAIR = re.compile(
    rf"\b({MONTH_NAME})(?: ((?:19|20)\d{{2}}))? to ({MONTH_NAME})(?: ((?:19|20)\d{{2}}))?\b",
    re.IGNORECASE,
)


def balance_level(row, literal, quotes):
    """Match either level in an explicit two-period balance row with no rate."""
    if (
        row.get("kind") != "publisher_pdf"
        or row.get("publisher") != "Statistics Canada"
        or not re.fullmatch(
            r"https://www150\.statcan\.gc\.ca/n1/daily-quotidien/(\d{6})/dq\1[a-z]-eng\.pdf",
            row.get("edition", ""),
        )
    ):
        return None
    text = clean(row["text"])
    header = re.compile(
        rf"\b({MONTH_NAME}) (20\d\d)[rp]? ({MONTH_NAME}) (20\d\d)[rp]? \1 to \3 \4 (millions of dollars) % change"
    )
    headings = list(header.finditer(text))
    values = list(
        re.finditer(
            rf"\bBalances Goods ({NUMBER_CELL}) ({NUMBER_CELL}) \.\.\.(?= |$)", text
        )
    )
    if len(headings) == 1 and len(values) == 1:
        head, tail = headings[0], values[0]
        account = text[head.end() : tail.start()]
        if (
            account.startswith(" Exports Goods ")
            and " Imports Goods " in account
            and not re.search(
                r"\b(?:Table\s*\d|Chart|thousand|million|billion|percent|revision)",
                account,
                re.IGNORECASE,
            )
            and any(head[0] in q for q in quotes)
        ):
            # The third number in each reported flow is a percentage.
            # The two levels cannot inherit that column's unit or vice versa.
            flow = list(
                re.finditer(
                    rf"\b(?:Exports|Imports) Goods ({NUMBER_CELL}) ({NUMBER_CELL}) ({NUMBER_CELL})(?= |$)",
                    account,
                )
            )
            places = [
                (c, col)
                for c in flow
                for col, v in enumerate(c.groups())
                if literal == v and any(c[0] in q for q in quotes)
            ]
            if (
                len(places) == 1
                and len(flow) == 2
                and flow[0][0].startswith("Exports ")
                and flow[1][0].startswith("Imports ")
                and literal not in tail.groups()
            ):
                return "% change" if places[0][1] == 2 else head[5]
    if len(headings) != 1 or len(values) != 1:
        return None
    head, item = headings[0], values[0]
    region = text[head.end() : item.start()]
    if (
        literal not in item.groups()
        or not region.startswith(" Exports Goods ")
        or " Imports Goods " not in region
        or re.search(
            r"\b(?:Table\s*\d|Chart|thousand|million|billion|percent|revision)",
            region,
            re.IGNORECASE,
        )
        or not all(
            any(token in quote for quote in quotes) for token in (head[0], item[0])
        )
    ):
        return None
    return head[5]


def mixed_change_header(pid, text, literal, quotes, display):
    """Read a change column only from a quoted header, matching period and complete data row."""
    prefix = display.partition("{{" + pid + "|" + literal + "}}")[0]
    stated = MONTH_PAIR.findall(re.split(r"[.;]\s", prefix)[-1])
    if len(stated) != 1:
        return None
    for header in quotes:
        if not re.match(
            r"Table\s*\d+\b|Table\d+\s", header, re.IGNORECASE
        ) or not re.search(
            r"\b(?:thousands|millions|billions) of \w+ % change$", header, re.IGNORECASE
        ):
            continue
        periods = list(MONTH_PAIR.finditer(header))
        if not periods or not all(m[4] for m in periods):
            continue
        levels = re.findall(
            rf"\b{MONTH_NAME} (?:19|20)\d{{2}}[rp]?\b",
            header[: periods[0].start()],
            re.IGNORECASE,
        )
        if not levels:
            continue
        columns = [
            i
            for i, m in enumerate(periods)
            if all(
                not q or q.casefold() == a.casefold()
                for q, a in zip(stated[0], (m[1], m[2] or m[4], m[3], m[4]))
            )
        ]
        if len(columns) != 1:
            continue
        for row in quotes:
            cells = re.fullmatch(
                rf"[^\d%:]{{2,130}}?\s+((?:{NUMBER_CELL}\s+)+{NUMBER_CELL})", row
            )
            if not cells:
                continue
            values = cells[1].split()
            if (
                len(values) != len(levels) + len(periods)
                or values[len(levels) + columns[0]] != literal
            ):
                continue
            if text.count(header) != 1 or text.count(row) != 1:
                continue
            following = text.partition(header)[2]
            if row not in following or re.search(
                r"\bTable\s*\d+", following.partition(row)[0], re.IGNORECASE
            ):
                continue
            # Return the quoted dated heading. Only its change column applies here.
            return core.Ref(passage=pid, quote=header)
    return None


def monthly_chart_header(pid, text, literal, quotes, display):
    """Bind a reading to the displayed series, never a tick before the chart title."""
    month = r"(?:January|February|March|April|May|June|July|August|September|October|November|December) (?:19|20)\d{2}"
    heading = re.compile(
        rf"Chart \d+[.]\s+(?:One-month|Monthly) percent change[^:]{{1,150}}?"
        rf"(?P<start>{month})\s+[-–]\s+(?P<end>{month})\s+Percent change",
        re.IGNORECASE,
    )
    for quote in quotes:
        label = heading.fullmatch(quote)
        if not label or len(re.findall(re.escape(quote), text)) != 1:
            continue
        start, end = (datetime.strptime(label[k], "%B %Y") for k in ("start", "end"))
        marker = "{{" + pid + "|" + literal + "}}"
        before, separator, after = display.partition(marker)
        if not separator:
            continue
        before = re.split(r"(?:[.;]|\band\b)\s+", before, flags=re.IGNORECASE)[-1]
        after = re.split(
            r"(?:[.;]|\band\b)\s+", after, maxsplit=1, flags=re.IGNORECASE
        )[0]
        names = r"January|February|March|April|May|June|July|August|September|October|November|December"
        month_pattern = re.compile(
            r"\b(" + names + r")(?:\s+((?:19|20)\d{2}))?\b", re.IGNORECASE
        )
        preceding, following = (
            month_pattern.findall(before),
            month_pattern.findall(after),
        )
        period = following[0] if following else preceding[-1] if preceding else None
        if (
            not period
            or period[0].casefold() != end.strftime("%B").casefold()
            or period[1]
            and int(period[1]) != end.year
        ):
            continue
        periods = (end.year - start.year) * 12 + end.month - start.month + 1
        after = text.split(quote, 1)[1].lstrip()
        for series in quotes:
            if not re.fullmatch(rf"{NUMBER_CELL}(?:\s+{NUMBER_CELL})+", series):
                continue
            nums = series.split()
            if (
                not 2 <= periods <= 48
                or len(nums) != periods
                or nums[-1] != literal
                or nums.count(literal) != 1
                or not after.startswith(series)
            ):
                continue
            # A truncated quote can masquerade as a full sequence unless the
            # next token is a real boundary.
            remainder = after[len(series) :]
            if remainder and not re.match(
                r"^\s+(?:Chart|Table)\s+\d+[.]", remainder, re.IGNORECASE
            ):
                continue
            return core.Ref(passage=pid, quote=quote)
    return None


def period_end(text):
    month = r"(January|February|March|April|May|June|July|August|September|October|November|December)"
    periods = set()
    for pattern in (
        month + r"[- ]quarter (?:of )?((?:19|20)\d{2})",
        r"(?:three months|quarter) ended\b[^.;:]{0,45}?"
        + month
        + r" \d{1,2},? ((?:19|20)\d{2})",
    ):
        periods.update(
            (m.casefold(), y) for m, y in re.findall(pattern, text, re.IGNORECASE)
        )
    return next(iter(periods)) if len(periods) == 1 else None


def first_money_cell(literal, text):
    """Recognize a unique level in a named monetary row; exclude per-unit/rate rows and later columns."""
    if not re.fullmatch(NUMBER_CELL, literal):
        return None
    hits = [
        m
        for m in re.finditer(re.escape(literal), text)
        if core.literal_in(literal, text[max(0, m.start() - 2) : m.end() + 2])
    ]
    if len(hits) != 1:
        return None
    hit = hits[0]
    prefix = text[max(0, hit.start() - 100) : hit.start()]
    label = re.split(r"[\d%:;()%]", prefix)[-1].strip(" ,$£¥€.")
    metrics = {
        k
        for k, v in coverage.METRICS.items()
        if re.search(r"\b(?:" + v + r")\b", label, re.IGNORECASE)
    }
    if len(metrics) != 1 or re.search(
        r"\b(?:per|margin|rate|unit|ratio|cents?|percent|change)\b",
        label,
        re.IGNORECASE,
    ):
        return None
    if re.match(
        r"\s*(?:%|cents?|basis points?|bps|pts)\b|\s*%",
        text[hit.end() :],
        re.IGNORECASE,
    ):
        return None
    # Keep the row label and the exact first cell as a verifiable local quote.
    offset = prefix.casefold().rfind(label.casefold())
    basis = re.findall(r"\b(GAAP|adjusted)\b", label, re.IGNORECASE)
    if not basis:
        basis = re.findall(
            r"\b(GAAP|adjusted)\s+[$€£¥]\s+change\b", text[: hit.start()], re.IGNORECASE
        )
    return (next(iter(metrics)), basis[-1].casefold() if basis else None), text[
        hit.start() - len(prefix) + offset : hit.end()
    ]


def corroborated_table_witness(pid, literal, witnesses, passages):
    """Recover a missing row quote only when two already-cited passages agree on metric and amount."""
    if pid not in witnesses or len(re.sub(r"\D", "", literal)) < 4:
        return None
    source = passages[pid]
    cell = first_money_cell(literal, clean(source["text"]))
    reporting_period = period_end(source["text"])
    if not cell or not source.get("edition") or not reporting_period:
        return None
    if any(
        other != pid
        and passages[other].get("edition") == source["edition"]
        and passages[other].get("available") == source.get("available")
        and period_end(passages[other]["text"]) == reporting_period
        and any(
            (confirmed := first_money_cell(literal, quote)) and confirmed[0] == cell[0]
            for quote in refs
        )
        for other, refs in witnesses.items()
    ):
        return core.Ref(passage=pid, quote=cell[1])
    return None


def sales_pair(pid, text, literal, quotes, display):
    """Allow a two-quarter money row, never an exception such as EPS in the same table."""
    for q in quotes:
        m = re.fullmatch(
            r"(millions of (?:euros|dollars) unless otherwise indicated\)) Q([1-4]) (20\d\d) Q([1-4]) (20\d\d) (Total net sales|Net sales|Total revenue) ([1-9]\d{0,2}(?:,\d{3})+) ([1-9]\d{0,2}(?:,\d{3})+)",
            q,
        )
        if (
            not m
            or text.count(q) != 1
            or re.match(r"[\d,.]| -?\d", text.partition(q)[2])
        ):
            continue
        if 4 * int(m[5]) + int(m[4]) != 4 * int(m[3]) + int(m[2]) + 1:
            continue
        left, right = ["{{" + pid + "|" + s + "}}" for s in (m[7], m[8])]
        name = m[6].casefold()
        unit = " million " + m[1].split()[2]
        if literal not in (m[7], m[8]) or m[7] == m[8]:
            continue
        patterns = [
            name + " " + verb + " " + left + " to " + right + unit
            for verb in ("went from", "rose from", "fell from", "moved from", "from")
        ]
        patterns += [
            name + " than the reported quarter" + s + "s " + right + unit
            for s in ("’", "'")
        ]
        if any(
            phrase in display.casefold()
            and display.count("{{" + pid + "|") == phrase.count("{{")
            for phrase in (s.casefold() for s in patterns)
        ):
            return core.Ref(passage=pid, quote=q)
    return None


def scoped_header(pid, text, literal, quotes, display):
    if row := sales_pair(pid, text, literal, quotes, display):
        return row
    if column := mixed_change_header(pid, text, literal, quotes, display):
        return column
    if chart := monthly_chart_header(pid, text, literal, quotes, display):
        return chart
    explicit_flat = [
        match[0] for quote in quotes for match in FLAT_MONEY_HEADER.finditer(quote)
    ]
    if explicit_flat and first_money_cell(literal, text):
        declarations = list(FLAT_MONEY_HEADER.finditer(text))
        if len({header_basis(m[0]).casefold() for m in declarations}) == 1:
            return core.Ref(passage=pid, quote=explicit_flat[0])
    return None


def archived_amount_basis(source, literal, quotes):
    """Bind a two-period revenue or expense row to its own quoted table.

    Only explicitly paired dollar columns with a printed scale can carry a
    currency past an intervening percent column. Exclude totals, counts and
    per-share values. Return the original first row as the dollar witness.
    """
    if (
        source.get("kind") != "wayback"
        or not source.get("url", "").startswith("https://web.archive.org/web/")
        or not re.fullmatch(r"\d{1,3}(?:,\d{3})+", literal)
    ):
        return None
    body = core.clean(source["text"])
    if body.count(literal) != 1:
        return None
    period = rf"{MONTH_NAME} \d{{1,2}}, 20\d\d % of Total Revenues"
    header = re.search(
        rf"(?:Fiscal )?Quarter Ended ({period}) ({period}) \(In (thousands|millions), except share and per share data\)",
        body,
    )
    if (
        not header
        or header[1] == header[2]
        or not re.search(
            r"Statements? of (?:Income|Operations) (?:\(Unaudited\) )?$",
            body[: header.start()],
        )
        or not any(header[0] in s for s in quotes)
    ):
        return None
    cell = r"\d{1,3}(?:,\d{3})+"
    label = r"(?:U\.S\. )?[A-Za-z][A-Za-z -]{2,59}"
    first = re.match(
        rf" Revenues: {label} \$ {cell} \$ {cell}(?![\d,.%]| %)", body[header.end() :]
    )
    if not first:
        return None
    entries = body[header.end() :]
    position = entries.find(literal)
    if position < 0 or position > 1100:
        return None
    prefix = entries[:position].replace("U.S.", "US")
    if re.search(
        r"\b(?:per|earnings|shares?|volumes?|units?|employees?|counts?|rates?|options?|cents?|thousands?|millions?|billions?|trillions?|EPS|AUD|USD|CAD|EUR|GBP)\b|[.;()£€¥]|[A-Za-z]\$",
        re.sub(r"\d+\.\d+ %", "%", prefix),
        re.IGNORECASE,
    ):
        return None
    section = prefix.rpartition(":")[0]
    if not section.endswith((" Revenues", " Cost of sales")):
        return None
    for quote in quotes:
        row = re.fullmatch(
            rf"(?:(?:Revenues|Cost of sales): )?({label}) (?:\$ )?({cell}) (?:\$ )?({cell})",
            quote,
        )
        if (
            row
            and literal in (row[2], row[3])
            and entries.count(quote) == 1
            and re.search(
                r"(?:^ ?|[:%\d] )" + re.escape(quote) + r"(?=$| [A-Za-z])", entries
            )
            and not re.search(
                r"\b(?:per|units?|shares?|volumes?|counts?|rates?|percent)\b",
                row[1],
                re.IGNORECASE,
            )
        ):
            return header[3], first[0].strip()
    return None
