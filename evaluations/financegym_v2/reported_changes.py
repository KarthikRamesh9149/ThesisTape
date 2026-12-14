"""Additional checked comparisons when the publisher supplies rounded figures."""

import re
from datetime import date, datetime, timedelta
from decimal import Decimal as D
from decimal import localcontext

from . import labour_tables, publisher_search

APPROX = re.compile(
    r"\b(?:about|approximately|roughly|implied|estimat\w*|around|approximate)\b",
    re.IGNORECASE,
)
CURRENCY = r"\$([1-9]\d{0,3}(?:\.\d+)?) million"
DOWN = (
    r"(?:down|dropped|fell|plunging|plummeted|declined|decreased) (\d+(?:\.\d+)?)% to "
    + CURRENCY
)
UP = r"(?:up|rose|grew|increased) (\d+(?:\.\d+)?)% to " + CURRENCY


def labour_count(literal, source, quotes, before, after, question):
    """Parentheses around unsigned headcounts in survey prose are not losses."""
    ref = labour_tables.period(question)
    if (
        not ref
        or not re.fullmatch(r"\d+\.\d million", literal)
        or source.count(f"({literal})") != 1
        or not source.count("job openings")
        or not re.search(rf"{ref:%B} {ref.year}\b", source, re.IGNORECASE)
        or re.search(r"\b(?:not|lower|higher|expected)\b", before, re.IGNORECASE)
        or not re.match(r"[,.; ]|$", after)
    ):
        return False
    key = re.fullmatch(
        rf"{ref:%B} (quits|layoffs and discharges) changed little at ",
        before,
        re.IGNORECASE,
    )
    if not key:
        return False
    sentence = re.search(
        r"Within separations, quits \((\d+\.\d million)\) and layoffs and discharges \((\d+\.\d million)\) changed little\.",
        source,
    )
    return bool(
        sentence
        and sentence[1 if key[1].lower() == "quits" else 2] == literal
        and any(sentence[0] in q for q in quotes)
    )


def _estimated(pid, label, unit, value, formula, quotes):
    return {
        "label": "Approximate " + label,
        "unit": unit,
        "value": format(value, "f"),
        "expression": formula,
        "operator": "estimate",
        "evidence_ids": [pid],
        "signed_terms": [[pid, q] for q in quotes],
        "rounded_inputs": True,
    }


def _services(question, cutoff, passages):
    ref = publisher_search.ppi_period(question, cutoff)
    if (
        not ref
        or not re.search(r"\bservices\b", question, re.IGNORECASE)
        or not re.search(r"contribut|percentage points", question, re.IGNORECASE)
        or not re.search(r"\bmonthly|month.over.month", question, re.IGNORECASE)
    ):
        return {}
    seen = {}
    for pid, p in passages.items():
        issue = publisher_search.ppi_lead(p.get("edition", ""), cutoff)
        text = p.get("text", "")
        if (
            not issue
            or issue.isoformat() != p.get("available")
            or p.get("kind") != "publisher_pdf"
            or p.get("locator") != "p. 1"
            or p.get("publisher") != "Bureau of Labor Statistics"
            or (issue.replace(day=1) - timedelta(days=1)).replace(day=1) != ref
            or not publisher_search.ppi_headline(text, issue)
        ):
            continue
        total = re.search(
            rf"The Producer Price Index for final demand (?:rose|increased|advanced) (\d\.\d) percent in {ref:%B}, seasonally adjusted",
            text,
        )
        portion = re.search(
            rf"(Nearly|About|Approximately) (one-half|two-thirds|three-quarters|one-third) of the {ref:%B} (?:increase|advance) in final demand prices is attributable to a \d\.\d-percent increase in the index for final demand services\.",
            text,
        )
        if not total or not portion or text.count("is attributable to") != 1:
            continue
        numerator, denominator = {
            "one-half": (1, 2),
            "two-thirds": (2, 3),
            "three-quarters": (3, 4),
            "one-third": (1, 3),
        }[portion[2]]
        seen[p["edition"]] = _estimated(
            pid,
            "contribution of services using the stated share as a proxy",
            "percentage points",
            D(total[1]) * numerator / denominator,
            f"{total[1]} × {numerator}/{denominator} (proxy for {portion[1].lower()} {portion[2]})",
            [total[0], portion[0]],
        )
    return {"C20": next(iter(seen.values()))} if len(seen) == 1 else {}


def _brands(question, cutoff, passages):
    """Infer changes only for a matched pair of named brands and a reconciling channel split."""
    q = question.partition("?")[0]
    period = re.search(
        r"\b(first|second|third|fourth)[ -]quarter (?:of )?(20\d\d)\b", q, re.IGNORECASE
    )
    if (
        not period
        or not re.search(r"year[- ]over[- ]year", q, re.IGNORECASE)
        or not all(
            re.search(term, q, re.IGNORECASE)
            for term in (
                r"\bbrand",
                r"\brevenue",
                r"wholesale",
                r"direct",
                r"erase|offset|absorb",
            )
        )
    ):
        return {}
    quarter = 1 + ("first", "second", "third", "fourth").index(period[1].lower())
    year = int(period[2])
    events = {}
    for pid, p in passages.items():
        text = p["text"]
        if (
            p.get("kind") != "wayback"
            or not p.get("available")
            or p["available"] > cutoff
        ):
            continue
        issue = date.fromisoformat(p["available"])
        month = issue.month + (issue.year - year) * 12
        if not quarter * 3 < month <= quarter * 3 + 3:
            continue
        history = re.search(
            rf"\bQ{quarter} revenues (?:rose|fell|grew|declined) \d+(?:\.\d+)?% year over year",
            text,
            re.IGNORECASE,
        )
        if not history:
            continue
        body = text[history.start() :]
        if (
            re.search(
                r"\b(?:forecast\w*|could|would|planned|may|expect\w*|guidance|projected|not|constant currency|currency.neutral|excluding|AUD|CAD|EUR|Canadian|Australian|fiscal)\b|[A-Z]\$",
                body,
                re.IGNORECASE,
            )
            or set(re.findall(r"\bQ[1-4]\b", body, re.IGNORECASE)) != {f"Q{quarter}"}
            or any(int(y) != year for y in re.findall(r"\b20\d\d\b", text))
            or re.search(
                r"\b(?:hypothetical|scenario|had expected|next quarter|target|guidance|prior year only|quarter.over.quarter|sequentially|forecast|forecasting|projected|rival|adjusted|constant.currency|not|no|CAD|AUD|HKD|NZD|MXN|SGD)\b",
                text,
                re.IGNORECASE,
            )
        ):
            continue
        lost = list(
            re.finditer(
                r"\b([A-Za-z][A-Za-z-]+) brand (?:continued, with revenues? |revenues? |sales )"
                + DOWN
                + r"(?:; |, with )(?:DTC|direct-to-consumer(?: sales)?) "
                + DOWN
                + r"(?: as | and |; )wholesale(?: sales)? "
                + DOWN
                + r"\.",
                body,
                re.IGNORECASE,
            )
        )
        gain = list(
            re.finditer(
                r"\b(?:The )?([A-Za-z][A-Za-z-]+) brand (?:(?:revenues?|sales) )?"
                + UP
                + r"(?=[,. ])",
                body,
                re.IGNORECASE,
            )
        )
        if len(gain) != 1 or len(lost) != 1:
            continue
        good, bad = gain[0], lost[0]
        if (
            good[1].casefold() == bad[1].casefold()
            or not all(
                re.search(rf"\b{re.escape(name)}\b", q, re.IGNORECASE)
                and re.search(
                    rf"\b{re.escape(name)}\b", p.get("title", ""), re.IGNORECASE
                )
                for name in (good[1], bad[1])
            )
            or not re.search(
                rf"\b{re.escape(good[1])} brand.{{0,65}}\bgain\b", q, re.IGNORECASE
            )
            or not re.search(
                rf"\b{re.escape(bad[1])}.{{0,12}}\bdecline\b", q, re.IGNORECASE
            )
        ):
            continue
        inc = D(good[3]) * D(good[2]) / (100 + D(good[2]))
        if (
            not inc
            or not D(good[3])
            or not all(D(bad[i]) > 0 for i in (3, 5, 7))
            or not all(0 < D(bad[j]) < 100 for j in (2, 4, 6))
        ):
            continue
        losses = [D(bad[j + 1]) * D(bad[j]) / (100 - D(bad[j])) for j in (2, 4, 6)]
        if (
            D(bad[3]) != D(bad[5]) + D(bad[7])
            or abs(losses[0] - sum(losses[1:])) > D("1.5")
            or any(len(m[0]) > 240 for m in (good, bad))
        ):
            continue
        gains = f"{good[3]} − {good[3]} ÷ (1 + {good[2]}/100)"
        negatives = [
            f"{bad[j + 1]} ÷ (1 − {bad[j]}/100) − {bad[j + 1]}" for j in (2, 4, 6)
        ]
        events[(good.groups(), bad.groups())] = {
            "C21": _estimated(
                pid,
                good[1] + " brand revenue increase",
                "million dollars",
                inc,
                gains,
                [history[0], good[0]],
            ),
            **{
                f"C{22 + i}": _estimated(
                    pid,
                    bad[1] + " " + name + " revenue decline (magnitude)",
                    "million dollars",
                    losses[i],
                    negatives[i],
                    [history[0], bad[0]],
                )
                for i, name in enumerate(("brand", "direct", "wholesale"))
            },
            "C25": _estimated(
                pid,
                "share of brand revenue gain offset",
                "percent",
                100 * losses[0] / inc,
                f"100 × ({negatives[0]}) ÷ ({gains})",
                [history[0], good[0], bad[0]],
            ),
        }
    return next(iter(events.values())) if len(events) == 1 else {}


def paired_revenue_source(question, cutoff, candidates):
    """Keep the complete comparison together even if individual figures rank higher."""
    if not re.search(r"\bbrand", question, re.IGNORECASE) or not re.search(
        r"wholesale", question, re.IGNORECASE
    ):
        return None
    rows = {
        str(i): p
        for i, p in enumerate(dict.fromkeys(candidates))
        if p.kind == "wayback" and len(p.text) <= 1000 and p.available <= cutoff
    }
    values = _brands(question, cutoff, {k: v.public() for k, v in rows.items()})
    return rows[values["C25"]["evidence_ids"][0]] if values else None


def _traffic_offset(question, cutoff, passages):
    """Reconcile a decline in customer transactions with comparable sales.

    On a common-store basis, sales = transactions × spend per transaction.
    A rate for average spend is not itself a contribution in points. Only
    compare the published changes when the product agrees to reported precision.
    """
    if not (
        re.search(r"\btransactions?\b", question, re.IGNORECASE)
        and re.search(
            r"\b(?:cushion|offset|absorb|mitigate|counteract)\w*\b",
            question,
            re.IGNORECASE,
        )
        and re.search(r"\b(?:quarter|Q[1-4])\b", question, re.IGNORECASE)
    ):
        return {}
    figures = {}
    statement = re.compile(
        r"(?:^|(?<=[.!?] ))(The comparable (?:store )?sales decrease of (\d{1,2}\.\d)% "
        r"for the (?:13|thirteen) weeks ended ([A-Z][a-z]+ \d{1,2}, 20\d\d) was (?:driven by|due to) "
        r"an? (\d{1,2}\.\d)% decrease in (?:customer )?transactions and an? "
        r"(\d{1,2}\.\d)% increase in average (?:ticket|transaction (?:amount|value))\.)"
    )
    for pid, p in passages.items():
        issuer = re.split(
            r",| (?:Inc\.?|Corp\.?|Corporation|Ltd\.?)\b", p.get("publisher", "")
        )[0].strip()
        if not (
            p.get("kind") == "sec_filing"
            and len(issuer) >= 3
            and re.search(rf"(?<!\w){re.escape(issuer)}(?!\w)", question, re.IGNORECASE)
            and p.get("title", "").startswith(
                p["publisher"] + " — SEC 10-Q, accession "
            )
            and re.fullmatch(
                r"https://www\.sec\.gov/Archives/edgar/data/\d+/\d{18}/[^/?#]+\.htm[l]?",
                p.get("edition", ""),
            )
            and p.get("available")
            and p["available"] <= cutoff
        ):
            continue
        for witness, sales, period, traffic, ticket in statement.findall(p["text"]):
            try:
                end = datetime.strptime(period, "%B %d, %Y").date()
                filing = date.fromisoformat(p["available"])
            except ValueError:
                continue
            if (
                not p.get("locator", "").endswith(f"period ended {end}")
                or not 0 <= (filing - end).days <= 90
                or len(witness) > 240
            ):
                continue
            net, visits, spend = map(D, (sales, traffic, ticket))
            if not (0 < net < visits < 100 and spend > 0):
                return {}
            if abs((100 - visits) * spend / 100 - (visits - net)) > D("0.15"):
                return {}
            figures[(p["edition"], end, net, visits, spend)] = (pid, witness)
    if len(figures) != 1:
        return {}
    (_, end, net, visits, spend), (pid, witness) = next(iter(figures.items()))
    delta = visits - net
    return {
        "C26": _estimated(
            pid,
            f"spending offset to the comparable transaction decline, quarter ended {end}",
            "percentage points",
            delta,
            f"(-{net}) − (-{visits})",
            [witness],
        ),
        "C27": _estimated(
            pid,
            f"share of the comparable transaction decline offset, quarter ended {end}",
            "percent",
            delta * 100 / visits,
            f"({visits} − {net}) ÷ {visits} × 100",
            [witness],
        ),
    }


def _backlog_years(question, cutoff, passages):
    """A stock divided by an annual sales pace, never a scheduled delivery date."""
    if not all(
        re.search(p, question, re.IGNORECASE)
        for p in (
            r"\bbacklog\b",
            r"\bhow many years\b",
            r"\bannual (?:shipment|sales|delivery) (?:pace|rate|volume)\b",
            r"\bguidance\b",
        )
    ):
        return {}
    from .issuer_events import ANNUAL_UPDATE

    title_pattern = re.compile(
        r"([^|]{3,110}) Announces (First|Second|Third|Fourth) Quarter (20\d\d) Financial Results",
        re.IGNORECASE,
    )
    order_pattern = re.compile(
        r"[•●]?\s*Expected sales backlog of (\d+(?:\.\d+)?)\s*(GW|MW|units)\.?"
    )
    figures = {}
    for pid, p in passages.items():
        if (
            p.get("kind") != "sec_current_report"
            or not p.get("available")
            or p["available"] > cutoff
        ):
            continue
        source = re.fullmatch(
            r"https://www\.sec\.gov/Archives/edgar/data/\d+/(\d{18})/[^/?#]+\.html?",
            p.get("edition", ""),
        )
        loc = re.fullmatch(
            r"(EX-99\.\d{1,2}) (release|guidance table) · (\d{10}-\d\d-\d{6})",
            p.get("locator", ""),
        )
        if not source or not loc or loc[3].replace("-", "") != source[1]:
            continue
        try:
            date.fromisoformat(p["available"])
        except (TypeError, ValueError):
            continue
        group = figures.setdefault((p["edition"], p["available"], loc[1]), {})
        text = p["text"]
        if loc[2] == "release":
            if title_pattern.fullmatch(text):
                group.setdefault("issuer", {})[text] = pid
            if order_pattern.fullmatch(text):
                group.setdefault("orders", {})[text] = pid
        elif " | Prior Current | " in text:
            group.setdefault("guidance", {})[text] = pid
    candidates = []
    for (_, available, _), group in figures.items():
        if not all(
            len(group.get(k, {})) == 1 for k in ("issuer", "orders", "guidance")
        ):
            continue
        (title, issuer), (backlog, bid), (table, tid) = (
            next(iter(group[k].items())) for k in ("issuer", "orders", "guidance")
        )
        company, quarter, year = title_pattern.fullmatch(title).groups()
        name = re.sub(r",? (?:Inc|Corp|Ltd)\.?$", "", company)
        if not re.search(rf"(?<!\w){re.escape(name)}(?!\w)", question, re.IGNORECASE):
            continue
        if (
            not re.search(rf"\b{quarter}[ -]quarter {year}\b", question, re.IGNORECASE)
            or year != available[:4]
        ):
            continue
        heading, _, *rows = table.split(" | ")
        heading_match = ANNUAL_UPDATE.fullmatch(heading)
        if not heading_match or heading_match[1] != year:
            continue
        sales = [
            line for line in rows if line.startswith(("Volume Sold ", "Shipments "))
        ]
        if len(sales) != 1:
            continue
        order = order_pattern.fullmatch(backlog)
        qty = rf"(\d+(?:\.\d+)?)\s*{order[2]}"
        band = re.fullmatch(
            rf"(?:Volume Sold|Shipments)(?: \(\d+\))? {qty} to {qty} Unchanged",
            sales[0],
        )
        if not band or not (0 < D(band[1]) < D(band[2]) and D(order[1]) > 0):
            continue
        years = 2 * D(order[1]) / (D(band[1]) + D(band[2]))
        calc = _estimated(
            tid,
            "backlog coverage at the midpoint of annual volume guidance",
            "years",
            years,
            f"{order[1]} ÷ (({band[1]} + {band[2]}) ÷ 2)",
            [heading + " | Prior Current", sales[0]],
        )
        calc["coverage_years"] = True
        calc["evidence_ids"].extend([bid, issuer])
        calc["signed_terms"].extend([[bid, backlog], [issuer, title]])
        candidates.append(calc)
    return {"C28": candidates[0]} if len(candidates) == 1 else {}


def derive(question, cutoff, passages):
    with localcontext() as ctx:
        ctx.prec = 28
        return (
            labour_tables.midpoint(question, cutoff, passages)
            | _services(question, cutoff, passages)
            | _brands(question, cutoff, passages)
            | _traffic_offset(question, cutoff, passages)
            | _backlog_years(question, cutoff, passages)
        )


def bind(claim, calculations):
    for key in re.findall(r"\{\{(C\d+)\}\}", claim.text):
        entry = calculations.get(key, {})
        if entry.get("rounded_inputs") and (
            not APPROX.search(claim.text)
            or re.search(r"\b(?:exact|exactly|precisely)\b", claim.text, re.IGNORECASE)
        ):
            raise ValueError(
                "State that the amount is an estimate from rounded source figures"
            )
        if entry.get("coverage_years") and not (
            re.search(r"\{\{" + key + r"\}\} years?\b", claim.text, re.IGNORECASE)
            and re.search(r"\bmidpoint\b", claim.text, re.IGNORECASE)
        ):
            raise ValueError("State years at the midpoint of annual volume guidance")
        if (
            key == "C19"
            and entry.get("unit") == "openings"
            and not re.search(
                r"\{\{C19\}\} (?:job )?openings\b", claim.text, re.IGNORECASE
            )
        ):
            raise ValueError("Use the calculated threshold in whole job openings")
