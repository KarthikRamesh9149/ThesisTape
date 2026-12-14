"""Locate financial statements by their headings and reported line items in long publisher PDFs."""

import re
from collections import Counter, defaultdict
from dataclasses import replace
from functools import lru_cache

# These are accounting concepts and common issuer terminology. Only original text is returned.
STATEMENTS = {
    "income": (
        r"income statement|statement of (income|operations|earnings)|revenues?|sales|top.?line|(?:net|gross|operating|profit) margins?|net (?:profit|income|earnings)|operating (?:profit|income|earnings)|ebitda?|cost of (?:sales|goods)|profitabil|earnings per share|income tax|effective tax|cash conversion cycle|(?:dio|dso|dpo)\b",
        r"(?:statements?|results)\s+of\s+(?:consolidated\s+)?(?:operations|earnings|income|profit (?:or|and) loss)|(?:consolidated\s+)?income statements?",
        (
            r"net sales|revenues?",
            r"cost of (?:goods|sales|revenue)",
            r"gross (?:profit|margin)",
            r"operating (?:income|profit|loss|expenses)",
            r"income tax|tax expense",
            r"net (?:income|earnings|loss|profit)",
            r"earnings per share|per (?:common )?share",
        ),
    ),
    "balance": (
        r"balance sheets?|financial position|assets?|liabilit|liquidity|(?:(?:shareholders?|book) (?:value|equity))|liquidat|total debt|debt on|debt to|borrowing|working capital|current ratio|quick ratio|inventor|receivabl|payabl|cash conversion cycle|pp[&n]?e|property.{0,10}plant|(?:dio|dso|dpo)\b",
        r"(?:consolidated\s+)?balance sheets?|statements? of (?:consolidated\s+)?financial (?:condition|position)",
        (
            r"current assets",
            r"current liabilities",
            r"cash and cash equivalents",
            r"accounts? receivable|receivables|inventor",
            r"total assets",
            r"total liabilities",
            r"retained earnings|shareholders.{0,3} equity|stockholders.{0,3} equity",
            r"property.{0,8}plant|long.term debt",
        ),
    ),
    "cash": (
        r"cash ?flows?|cashflow|cash conversion(?! cycle)|cash from|cap(?:ital )?ex(?:penditure)?s?|free cash|depreciation|amortization|dividends?|repurchase|buyback|cash paid|cash generation",
        r"statements?\s+of\s+(?:consolidated\s+)?cash flows?|(?:consolidated\s+)?cash flow statements?",
        (
            r"operating activities|operating cash flows?",
            r"investing activities",
            r"financing activities",
            r"depreciation|amortization",
            r"capital expenditures|(?:purchase|additions?).{0,26}(?:property|equipment)",
            r"cash (?:provided|used)|net cash",
            r"dividends|repurchases?|purchase of treasury",
        ),
    ),
}
# Formula inputs that a question may name only by their ratios or abbreviations.
ROWS = (
    (
        r"net (?:profit|income|earnings)|profit margin|net margin|cashflow conversion|cash flow conversion",
        r"net (?:income|earnings|loss|profit)|earnings attributable",
    ),
    (
        r"revenues?|sales|margin|top.?line|cash conversion cycle|\bdso\b",
        r"(?:net |total )?(?:revenues?|sales)\b",
    ),
    (
        r"operating (?:income|profit|margin)|ebitda?|gross margin",
        r"operating (?:income|earnings|profit|loss)|income from operations|gross (?:profit|margin)",
    ),
    (
        r"(?:capex|capital expenditure|free cash)",
        r"(?:purchase|acquisition|additions?|payments?).{0,30}(?:property|equipment|fixed assets)|capital expenditures",
    ),
    (r"ebitda|depreciation|amortization", r"depreciation|amortization"),
    (
        r"free cash|cash flow|cashflow",
        r"cash.{0,26}(?:operating activities|operations)",
    ),
    (r"assets?|current ratio|working capital", r"total (?:current )?assets"),
    (r"liabilit|current ratio|working capital", r"total (?:current )?liabilities"),
    (
        r"debt|leverage|borrowing",
        r"long.term debt|borrowings|short.term debt|current maturities",
    ),
    (r"inventory|cash conversion cycle|\bdio\b", r"inventor(?:y|ies)"),
    (r"receivabl|cash conversion cycle|\bdso\b", r"(?:accounts?|trade) receivable"),
    (r"payabl|cash conversion cycle|\bdpo\b", r"(?:accounts?|trade) payable"),
    (r"pp[&n]?e|property.{0,10}plant", r"property.{0,8}plant|property and equipment"),
    (
        r"dividend|repurchase|buyback",
        r"dividends (?:paid|declared)|(?:repurchase|purchase).{0,18}(?:stock|shares|treasury)",
    ),
)
NUMERIC = re.compile(r"(?<!\w)(?:\(?-?\$?\s*\d[\d,]*(?:\.\d+)?%?\)?)(?!\w)")
INTENTS = {k: re.compile(v[0], re.IGNORECASE) for k, v in STATEMENTS.items()}
HEADINGS = {k: re.compile(v[1], re.IGNORECASE) for k, v in STATEMENTS.items()}
LINE_ITEMS = {
    k: tuple(re.compile(p, re.IGNORECASE) for p in v[2]) for k, v in STATEMENTS.items()
}
QUERY_ROWS = [
    (re.compile(q, re.IGNORECASE), re.compile(p, re.IGNORECASE)) for q, p in ROWS
]


def row_chunks(layout, size=780):
    """Keep complete neighboring printed rows together without adding headers or numbers."""
    if not any(p.search(layout) for p in HEADINGS.values()):
        return
    rows = [" ".join(line.split()) for line in layout.splitlines() if line.strip()]
    batch = []
    for row in rows:
        if batch and sum(map(len, batch)) + len(batch) + len(row) > size:
            if len(batch) > 1:
                yield " ".join(batch)
            batch = batch[-1:] if len(batch[-1]) + len(row) < size else []
        if len(row) <= size:
            batch.append(row)
        else:
            batch = []
    if len(batch) > 1:
        yield " ".join(batch)


@lru_cache(maxsize=32000)
def signature(text):
    return (
        len(NUMERIC.findall(text)),
        {
            key: (
                bool(HEADINGS[key].search(text)),
                tuple(i for i, p in enumerate(pats) if p.search(text)),
            )
            for key, pats in LINE_ITEMS.items()
        },
    )


def statement_rows(rows, queries, max_rows):
    """Return original row indices. A contents page alone cannot qualify as a statement."""
    question = " ".join(queries)
    wanted = [k for k, p in INTENTS.items() if p.search(question)]
    if not wanted or not max_rows:
        return []
    # First identify the relevant issuer in a mixed web search. A secondary search mentioning
    # revenue must not displace the leading operational disclosure in the user's question.
    if len({r.edition for r in rows}) > 1 and not re.search(
        r"income statements?|balance sheets?|statements? of (?:cash flows|income|earnings)|cash flow statements?",
        queries[0],
        re.IGNORECASE,
    ):
        return []
    by_edition = defaultdict(dict)
    for i, row in enumerate(rows):
        if row.kind == "publisher_pdf" and row.locator.startswith("p. "):
            by_edition[row.edition].setdefault(row.locator, []).append(i)
    # Short releases already fit the normal per-clause search. A single page-open retains its original behavior.
    originals = {k: v for k, v in by_edition.items() if len(v) >= 18}
    if not originals:
        return []
    terms = [p for q, p in QUERY_ROWS if q.search(question)]
    years = set(re.findall(r"\b(?:19|20)\d{2}\b", question))
    candidates = defaultdict(list)
    for edition, pages in originals.items():
        for loc, indices in pages.items():
            sigs = [signature(rows[i].text) for i in indices]
            density = max(n for n, _ in sigs)
            if density < 12:
                continue
            for key in wanted:
                recognized = set().union(*(s[key][1] for _, s in sigs))
                heading = any(s[key][0] for _, s in sigs)
                if len(recognized) < (3 if heading else 5):
                    continue
                # Distinguish an actual statement from a note merely mentioning its title.
                strongest = max(len(s[key][1]) for _, s in sigs)
                page = (
                    3 * len(recognized)
                    + 1.8 * strongest
                    + 8 * heading
                    + min(density, 70) / 8
                )
                page += min(
                    4, len({y for i in indices for y in years if y in rows[i].text})
                )
                rank = []
                for i, (n, s) in zip(indices, sigs, strict=True):
                    text = rows[i].text
                    found = sum(bool(p.search(text)) for p in terms)
                    rank.append(
                        (
                            2.5 * found
                            + len(s[key][1])
                            + min(n, 45) / 14
                            + 0.4 * s[key][0],
                            i,
                        )
                    )
                value, idx = max(rank, key=lambda pair: (pair[0], -pair[1]))
                candidates[key].append((-(page + value), edition, loc, idx))
    # Allocate evidence to each contributing statement before a second page from any one family.
    queues = [sorted(candidates[k]) for k in wanted if candidates[k]]
    picked = []
    seen = Counter()
    for depth in range(3):
        for queue in queues:
            if len(queue) > depth:
                _, edition, loc, idx = queue[depth]
                if not seen[edition, loc] and len(picked) < max_rows:
                    picked.append(idx)
                    seen[edition, loc] += 1
    return picked


# Recover literal operand rows on a statement page that the reader has already reached.
# Consolidated totals precede narrower variants in the choice of labels, irrespective of issuer.
AMOUNT = r"(?:[$€£¥]\s*)?(?:\(\s*)?[−-]?\d[\d,]*(?:\.\d+)?(?:\s*\))?"
SERIES = rf"\s+{AMOUNT}(?:\s+{AMOUNT}){{1,7}}"
PAYOUT = r"dividend payout|payout ratio|cash dividends paid"
FORMULA_ROWS = [
    (
        PAYOUT,
        "cash",
        [
            [
                r"(?:cash )?dividends paid(?: to (?:common )?(?:shareholders|stockholders))?",
                r"payments? of (?:cash )?dividends",
                r"(?<!net of )(?<!of )(?:cash )?dividends",
            ]
        ],
    ),
    (
        PAYOUT,
        "income",
        [
            [
                r"net (?:earnings|income)(?:\s*\(loss\))? attributable to (?!noncontrolling|non-controlling|minority)[^\d$]{1,85}?"
            ]
        ],
    ),
    (
        r"net (?:profit|income|earnings) margin|net margin",
        "income",
        [
            [
                r"net (?:earnings|income|profit)(?:\s*\(loss\))? attributable to (?!noncontrolling|non-controlling|minority)[^\d$]{1,85}?",
                r"net (?:earnings|income|profit)(?:\s*\(loss\))?",
            ],
            [
                r"total (?:revenues?|net sales)",
                r"net (?:revenues?|sales)",
                r"revenues?",
            ],
        ],
    ),
    (
        r"gross (?:profit )?margin",
        "income",
        [
            [r"gross profit", r"gross margin"],
            [
                r"total (?:revenues?|net sales)",
                r"net (?:revenues?|sales)",
                r"revenues?",
            ],
        ],
    ),
    (
        r"operating (?:profit )?margin",
        "income",
        [
            [r"operating (?:income|profit|earnings)", r"income from operations"],
            [
                r"total (?:revenues?|net sales)",
                r"net (?:revenues?|sales)",
                r"revenues?",
            ],
        ],
    ),
    (
        r"current ratio|working capital",
        "balance",
        [[r"total current assets"], [r"total current liabilities"]],
    ),
]
FORMULA_ROWS = [
    (
        re.compile(q, re.IGNORECASE),
        family,
        [
            [re.compile(r"\b" + label + SERIES, re.IGNORECASE) for label in ordered]
            for ordered in labels
        ],
    )
    for q, family, labels in FORMULA_ROWS
]


def missing_formula_rows(visible, pool, question, chars):
    """Return original multi-period line items missing from the visible text on the same page."""
    result = []
    specs = [
        (family, labels)
        for intent, family, labels in FORMULA_ROWS
        if intent.search(question)
    ]
    if not specs:
        return result
    pages = {(p.edition, p.locator): [] for p in visible}
    for p in [*visible, *pool]:
        if (p.edition, p.locator) in pages:
            pages[p.edition, p.locator].append(p)
    for family, labels in specs:

        def coverage(items, family=family):
            return len({i for p in items for i in signature(p.text)[1][family][1]})

        statements = [
            (key, items)
            for key, items in pages.items()
            if any(HEADINGS[family].search(p.text) for p in items)
        ]
        for key, items in sorted(statements, key=lambda pair: -coverage(pair[1])):
            matched = []
            for patterns in labels:
                # Prefer the specific label, then the longest unbroken run of figures.
                for pattern in patterns:
                    hits = [
                        (m[0].strip(), p)
                        for p in items
                        for m in pattern.finditer(p.text)
                    ]
                    if hits:
                        matched.append(
                            max(
                                hits,
                                key=lambda x: (
                                    len(NUMERIC.findall(x[0])),
                                    len(x[0]),
                                    x[0],
                                ),
                            )
                        )
                        break
            if len(matched) != len(labels):
                continue
            for text, p in matched:
                # Preserve the surrounding cash-flow classification and signed financing rows.
                if (
                    family == "cash"
                    and re.search(PAYOUT, question, re.IGNORECASE)
                    and len(p.text) <= chars
                    and not any(
                        p.text in v.text
                        for v in [*visible, *result]
                        if (v.edition, v.locator) == key
                    )
                ):
                    result.append(p)
                    chars -= len(p.text)
                    continue
                if len(text) <= chars and not any(
                    text in old.text
                    for old in [*visible, *result]
                    if (old.edition, old.locator) == key
                ):
                    result.append(replace(p, text=text))
                    chars -= len(text)
            break
    return result


# An MD&A explanation, a segment comparison and a payout note use different language from statement totals.
DISCLOSURES = (
    (
        r"(?:dr[io]ve|explain|why|factor|high.growth|growth company|reason).{0,60}(?:sales|revenue|margin|profit|growth)|(?:sales|revenue|margin|profit).{0,50}(?:driver|because|growth company)|high.growth company",
        (
            r"\b(?:revenues?|sales|operating margin|gross margin)\b",
            r"increased|decreased|grew|growth (?:of|in)|higher|lower",
            r"driven by|primarily (?:due|attributable|reflect)|due (?:primarily )?to|result(?:ed|ing) from|attributable to|because of",
            r"\bsegment\b|volume|pricing|price increases?|acquisition|currency|foreign exchange",
        ),
    ),
    (
        r"region|geographic|segment|business unit|topline performance",
        (
            r"\b(?:revenues?|sales|operating profit)\b",
            r"\b(?:regional|operations|segment|geograph\w+|markets?)\b",
            r"increase|decrease|grew|decline|compared (?:with|to)|versus",
            r"current (?:year|quarter)|prior (?:year|quarter)|previous year",
        ),
    ),
    (
        r"repurchas|buyback|treasury stock",
        (
            r"share repurchase|stock repurchase|repurchased|purchased.{0,30}its (?:common )?shares",
            r"repurchase program|repurchased.{0,25}shares",
            r"quarter|three months",
            r"full year|fiscal year|during fiscal|twelve months",
            r"million|billion|total cost|average price",
        ),
    ),
    (
        r"liquidat|book value|per.share equity|net asset value",
        (
            r"book value per (?:common )?share|\btbvps\b|\bbvps\b|net asset value per share",
            r"tangible book value|common (?:equity|shareholders)|tangible common",
            r"per (?:common )?share|per diluted share",
            r"shares outstanding|weighted.average shares",
        ),
    ),
    (
        r"effective tax|tax rate",
        (
            r"effective (?:income )?tax rate",
            r"statutory|reconciliation|tax provision|income taxes",
            r"primarily|compared|change|increase|decrease",
            r"\d[.,]?\d*\s*%",
        ),
    ),
    (
        r"forecast|guidance|outlook|production rate",
        (
            r"expect|guidance|forecast|outlook|estimate",
            r"increas|decreas|rais|reduc|produc|deliver",
            r"quarter|per month|per year|full year",
            r"\d[.,]?\d*",
        ),
    ),
)
DISCLOSURES = [
    (re.compile(q, re.IGNORECASE), tuple(re.compile(v, re.IGNORECASE) for v in pats))
    for q, pats in DISCLOSURES
]


def disclosure_rows(passages, question, chars):
    topics = [p for q, p in DISCLOSURES if q.search(question)]
    if not topics:
        return []
    # Preserve alternative regions and reporting periods on different pages or in different paragraphs.
    best = {}
    for p in passages:
        ranked = 0
        for pats in topics:
            hits = [bool(pattern.search(p.text)) for pattern in pats]
            if hits[0] and sum(hits) >= 2:
                ranked = max(
                    ranked,
                    4 * sum(hits)
                    + 2 * hits[1]
                    + min(10, len(NUMERIC.findall(p.text))) / 4,
                )
        if ranked:
            if re.search(
                r"forward.looking statements|table of contents.{0,35}item \d",
                p.text,
                re.IGNORECASE,
            ):
                ranked *= 0.55
            key = (p.edition, p.locator)
            order = (-ranked, p.edition, p.locator, p.text)
            if key not in best or order < best[key][0]:
                best[key] = (order, p)
    result = []
    for _, p in sorted(best.values(), key=lambda pair: pair[0]):
        if len(p.text) <= chars and len(result) < 3:
            result.append(p)
            chars -= len(p.text)
    return result
