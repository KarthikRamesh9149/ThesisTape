"""A bounded second read of primary tables and explanatory notes on original PDF pages."""

import re
from collections import defaultdict
from dataclasses import replace

from .filing_context import expand_filing_context, fingerprints, pack_page, wire_chars
from .filing_pages import HEADINGS, LINE_ITEMS
from .research_policy import admissible

# Financial questions often name a derived metric rather than the statement it depends on.
FAMILY = {
    "income": r"capital.intensi|inventory turnover|sold its invent|p&l|profit margin|revenue growth|days (?:of )?(?:sales|inventory|payables)|fixed asset turnover|gross margins?|ebit|net income|sales growth|income statement",
    "balance": r"capital.intensi|inventory turnover|sold its invent|working capital|current ratio|quick ratio|inventor|balance sheet|financial position|fixed asset turnover|days (?:of )?(?:sales|inventory|payables)",
    "cash": r"capital.intensi|acquisitions?|acquired|cash flows?|cashflow|depreciation|amortization|cash from|capex|ebitda",
}
# Each row describes a distinct investigative lead. Strength comes from a combination
# of a section heading, commercial language, comparison terms and numerical evidence.
LEADS = (
    (
        r"acqui",
        r"(?:note\s*\d+[.:-]?\s*|business\s+)(?:acquisitions?|combinations?)|purchase price allocation",
        r"acquired|consideration|fair value|purchase price|acquisition of|business combination|goodwill|acquired assets",
    ),
    (
        r"spin.?off|spinning|divest",
        r"spin.off|separation|discontinued operations|divestiture",
        r"separat\w* costs?|divest\w*|distribution|spin.off|sale of|dispos\w+|transition",
    ),
    (
        r"lawsuit|legal|lawsuits|litigat",
        r"legal (?:proceedings|actions)|\w+ litigation|contingencies|class action",
        r"lawsuit|court|plaintiff|settlement|litigation|defendant|damages|appeal|complaint|alleg\w+",
    ),
    (
        r"customer|concentration",
        r"customers?|concentration|major clients|dependenc",
        r"accounted for|one customer|single customer|two customers|limited number|customers?|substantial portion|depend\w+|significant portion|sales to",
    ),
    (
        r"geograph|international sales|regional|operates? in",
        r"geographic|geographical|regional sales|division[s:]|reportable segments",
        r"asia|europe|united states|africa|canada|latin america|international|region|middle east|operations",
    ),
    (
        r"segment|product categor|service categor|top line",
        r"segment results|results by segment|business segments|disaggregat\w+|product categor|sales change|reportable segments|comparable sales",
        r"segment|revenue|income|operating profit|sales|product|service|change|category|domestic|managed basis",
    ),
    (
        r"gross margin|drove.*(?:revenue|sales)|real change|passthrough|fx movement|exclude.*impact",
        r"gross profit|gross margin|cost of (?:sales|products)|sales change|organic sales|sales growth|net sales|net revenue",
        r"primarily|higher|lower|increase|decrease|change|driven|volume|organic|acquisitions?|currency|pricing|foreign exchange|pass.through|compared|offset",
    ),
    (
        r"debt|maturit",
        r"long.term debt|maturities|borrowings",
        r"debt|credit|notes|interest rate|maturities|financing|due|principal|matur\w+",
    ),
    (
        r"dividend",
        r"dividend increases?|dividends per share|cash dividends",
        r"consecutive|increases?|dividends?|declared|paid|payout|per share",
    ),
    (
        r"retiree|pension",
        r"benefit payments|postretirement|pension",
        r"expected|pay|payments|pension|health care|benefits|retire\w+",
    ),
    (
        r"retai\w+.*(?:member|customer)",
        r"retention|attrition|renewal",
        r"fees|retention|acquisitions|renewal|members|growth|increased",
    ),
    (
        r"interest coverage|adjusted ebit",
        r"reconciliation|interest expense",
        r"adjusted|ebit\w*|interest expense|consolidated|depreciation|operating income",
    ),
    (
        r"restructur",
        r"restructuring|impairment charges",
        r"restructuring|impairment|charges|expense|plan|cost|productivity",
    ),
    (
        r"cyclic|industry|primary customers?|gross margins?|operate[s]? in",
        r"overview|item 1\.?\s+business|our business|cyclical|general development",
        r"industr\w+|customers?|services|company|business|operations|provider|financial institution|leading|global|manufactur\w+",
    ),
    (
        r"ceo|chief executive",
        r"chief executive|appointment",
        r"appointment|director|previously|served|president|effective|chief executive",
    ),
    (
        r"cash.*equivalents",
        r"cash and cash equivalents|operating income",
        r"cash and cash equivalents|quarter|month|operating income|cash flows|cash equivalents",
    ),
    (
        r"capital.intensi",
        r"capital expenditures|operating revenues|net revenues|capital spend",
        r"capital expenditures|investment|expenditures|property|revenue|equipment|capital spending",
    ),
)


def selected_leads(question):
    return [
        (re.compile(heading, re.IGNORECASE), re.compile(terms, re.IGNORECASE))
        for trigger, heading, terms in LEADS
        if re.search(trigger, question, re.IGNORECASE)
    ]


def _pages(candidates, evidence, cutoff):
    def source(p):
        return p.edition, p.publisher, p.title, p.available

    roots = {
        source(p)
        for p in evidence.values()
        if p.kind == "publisher_pdf" and admissible(p, cutoff)
    }
    pages, conflict = {}, set()
    for p in candidates:
        if (
            p.kind != "publisher_pdf"
            or not p.page_views
            or source(p) not in roots
            or not admissible(p, cutoff)
        ):
            continue
        m = re.fullmatch(r"p\. ([1-9]\d*)", p.locator)
        if (
            not m
            or p.url != p.edition + "#page=" + m[1]
            or not any(p.text in v for v in p.page_views)
        ):
            continue
        key = (p.edition, p.locator)
        if key in pages and (
            pages[key].page_views != p.page_views or source(pages[key]) != source(p)
        ):
            conflict.add(key)
        pages[key] = p
    return {k: v for k, v in pages.items() if k not in conflict}


def rank(page, families, leads):
    text = page.page_views[0]
    numeric = len(re.findall(r"\d[\d,]*\.\d|\d[%)]|\b\d{3,}\b", text))
    for family in families:
        if HEADINGS[family].search(text[:490]):
            hits = sum(bool(r.search(text)) for r in LINE_ITEMS[family])
            if hits >= 3 and numeric >= 6:
                yield family, 20 + hits, 0
    for i, (head, terms) in enumerate(leads):
        hit = head.search(text)
        if not hit:
            continue
        matches = list(terms.finditer(text))
        weight = len({m[0].lower() for m in matches})
        score = (
            2 * weight
            + min(5, len(matches) / 3)
            + min(4, numeric / 8)
            + 3 * (hit.start() < 200)
        )
        if len(text) < 250 or ("...." in text and numeric < 12):
            score *= 0.45
        yield i, score, hit.start()


# Structured headings and the operative lines of footnotes take priority over incidental mentions.
FOCUS = (
    (r"capital.intensi", r"consolidated (?:operating )?revenues?\s*\(", 1250),
    (
        r"segment|product categor|service categor",
        r"segment results.{0,14}(?:basis|table)|summary of (?:business )?segment|segment information\s+(?:the|we)|revenues? by (?:product|service)",
        3300,
    ),
    (
        r"debt|maturit",
        r"(?:note\s*\d+[.:-]*\s*)?(?:debt outstanding|debt obligations|long.term debt obligations|schedule of maturities)",
        3000,
    ),
    (
        r"margin|earnings before",
        r"analysis of (?:consolidated )?(?:income|earnings|results)|cost of (?:goods|products) sold as a percentage|gross profit margin",
        1900,
    ),
    (
        r"legal|litigation|lawsuit",
        r"item\s+3[.:\s]+legal proceedings(?!\s*[.\d])|item\s+3[.:\s]+legal proceedings\.\s+[A-Z]|(?:formal|final|proposed|global) settlement agreement",
        1650,
    ),
    (
        r"geograph|territor|operat(?:e|es|ing) in\b",
        r"(?:reportable|geographic|operating) (?:segments|divisions).{0,80}(?:consist|include|compris|follows|1\))|(?:africa|asia|america).{0,45}(?:middle east|europe|asia).{0,60}(?:includes|consists|comprises)",
        2850,
    ),
    (r"cyclic", r"\bcyclical\b|\bcyclicality\b", 1100),
    (r"industry|sector", r"item\s*1\.?\s*[-–—:]?\s*business\b(?!\s*[.\d])", 2150),
    (
        r"primary customers?|customers? (?:by|of)|who.{0,35}customers?",
        r"(?:derive|generate|receive|depend on) (?:a )?(?:significant|substantial|large|major).{0,48}(?:revenue|sales).{0,45}(?:limited|government|customer|single)|(?:%|percent) of (?:our )?(?:total )?(?:revenues?|sales).{0,48}(?:contracts?|government|customers?)",
        1350,
    ),
    (
        r"exclude|organic|sales growth|revenue change",
        r"(?:sales|revenue) change\s+by|(?:components|drivers) of .{0,30}(?:sales|revenue) growth|organic (?:sales|growth).{0,48}divestitures",
        1900,
    ),
    (
        r"acqui",
        r"(?:note\s+)?\d+[.:\s]+\s*acquisitions?,?\s+(?:divestitures|mergers|investments|business)|(?:we|the company) (?:acquired|completed (?:the )?acquisition)|business combinations\s+(?:during|in)",
        2700,
    ),
    (
        r"spinning|spin.off|divest",
        r"(?:costs?|expense|gain).{0,100}(?:spin.off|separating|divestiture)|(?:spin.off|separation) (?:of|from)",
        2000,
    ),
    (
        r"retiree|pension",
        r"employee (?:benefits?|retirement) plans?|(?:pension|retirement) and postretirement|estimated future benefit payments",
        1750,
    ),
)


def terms_continue(page, question):
    return any(
        terms.search(page.page_views[0][:3000]) for _, terms in selected_leads(question)
    )


def focus_spans(pages, question):
    for intent, pattern, width in FOCUS:
        if not re.search(intent, question, re.IGNORECASE):
            continue
        regex = re.compile(pattern, re.IGNORECASE)
        ranked = []
        for key, p in pages.items():
            view = p.page_views[0]
            hit = regex.search(view)
            if not hit or len(view) < 180:
                continue
            value = (
                3 * (hit.start() < 225)
                + min(3, len(regex.findall(view)))
                + 7
                * bool(
                    re.search(
                        r"change by|employee (?:benefits?|retirement) plans?|estimated future benefit payments|(?:single|limited|government)\b",
                        hit[0],
                        re.IGNORECASE,
                    )
                )
                + 2 * bool(re.search(r"\b(?:note|item)\s*\d", hit[0], re.IGNORECASE))
            )
            ranked.append((-value, key, hit.start(), width))
        for priority, key, pos, width in sorted(ranked)[:3]:
            yield priority, key, pos, width
            # Follow a note spilling from the bottom of one page into the next
            # before unrelated mentions elsewhere in the same issuer document.
            p = pages[key]
            if len(p.page_views[0]) - pos < width and re.match(
                r"(?:note\s+)?\d", p.page_views[0][pos:], re.IGNORECASE
            ):
                nxt = (key[0], "p. " + str(int(key[1][3:]) + 1))
                if nxt in pages and terms_continue(pages[nxt], question):
                    yield priority, nxt, 0, min(3400, width + 500)


def supplement(packet, candidates, question, cutoff, *, extra=7200):
    """Never displace first-pass witnesses. Pay only for the marginal page span."""
    families = [k for k, t in FAMILY.items() if re.search(t, question, re.IGNORECASE)]
    leads = selected_leads(question)
    if not families and not leads:
        return packet
    pages = _pages(candidates, packet, cutoff)
    if not pages:
        return packet
    pools = defaultdict(list)
    for key, p in pages.items():
        for lens, score, pos in rank(p, families, leads):
            pools[lens].append((-score, key, pos))
    # First a bounded set of specific notes, then one page per accounting input.
    choices = [(k, pos, width) for _, k, pos, width in focus_spans(pages, question)]
    choices.extend(
        (k, pos, 4400)
        for _, _, k, pos in sorted(
            (i, cost, key, pos)
            for rows in pools.values()
            for i, (cost, key, pos) in enumerate(sorted(rows)[:5])
        )
    )
    used = 0
    result = dict(packet)
    initial_wire = wire_chars(packet.values())
    for key, pos, window in choices:
        p = pages[key]
        view = p.page_views[0]
        known = [
            x
            for x in result.values()
            if x.kind == "publisher_pdf" and (x.edition, x.locator) == key
        ]
        if any(
            (s.publisher, s.title, s.available, s.page_views)
            != (p.publisher, p.title, p.available, p.page_views)
            for s in known
        ):
            continue
        room = min(window, extra - used)
        if room < 220:
            break
        start = max(0, min(pos - room // 4, len(view) - room))
        text = view[start : start + room]
        if start:
            text = text.partition(" ")[2]
        if start + room < len(view):
            text = text.rpartition(" ")[0]
        if len(text) < 100:
            continue
        seen = set().union(*(fingerprints(c.text) for c in known))
        if len(fingerprints(text) - seen) < 12:
            continue
        merged = pack_page([*known, replace(p, text=text)], p.page_views)
        if not all(any(x.text in new.text for new in merged) for x in known):
            continue
        change = sum(len(x.text) for x in merged) - sum(len(x.text) for x in known)
        if change <= 0 or change + used > extra:
            continue
        rows = [x for x in result.values() if x not in known] + merged
        if wire_chars(rows) > initial_wire + extra + 1800:
            continue
        result = {f"P{i}": x for i, x in enumerate(rows, 1)}
        used += change
    return result


def read_filing(evidence, candidates, question, cutoff):
    first = expand_filing_context(evidence, candidates, question, cutoff)
    return supplement(first, candidates, question, cutoff)
