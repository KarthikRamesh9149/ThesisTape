"""Question-only routing and evidence diagnostics. No benchmark keys, answers or outcomes."""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from scripts.sol_baseline import json_bytes

from .evidence import day, digest, tokens
from .question_horizon import MONTH


@dataclass(frozen=True)
class Lens:
    pattern: str
    sources: str
    check: str
    counter: str


# Search vocabulary and decision risks, never evidence or additional required deliverables.
LENSES = {
    "ownership": Lens(
        r"institutional (?:buy\w*|sell\w*|inflows?|exits?|ownership|activity|divest\w*|hold\w*|accumul\w*|position\w*|stakes?|interest)|13[fdg]|holdings?|stakes?|ownership|shareholders?|hedge funds?|fund managers?|positions? in",
        "ownership filing reporting date / issuer share count",
        "Use filing and position dates separately. Compare shares on the same basis, including amendments.",
        "A price move or passive rebalance can change exposure without a conviction trade.",
    ),
    "insiders": Lens(
        r"insiders?|form 4|10b5|director.{1,30}(?:sale|purchase)|executive.{1,30}(?:sale|sold)",
        "Form 4 transaction code / issuer proxy",
        "Separate open-market sales, exercises, tax withholding and gifts. Check plan date and residual stake.",
        "A scheduled sale alone does not reveal motive.",
    ),
    "analysts": Lens(
        r"analysts?|brokerage|upgrad\w*|downgrad\w*|price targets?|ratings?|consensus|sell.side",
        "dated broker action / company outlook",
        "Distinguish a named analyst, consensus and management. Verify old and new targets, dates and currencies.",
        "A multiple change may explain the target without an earnings revision.",
    ),
    "clinical": Lens(
        r"clinical|FDA|EMA|drug|therapy|therapeutic|trial|biotech|phase [123IV]+|pdufa|patients?",
        "regulator decision / trial protocol results / company runway",
        "Separate endpoint, safety, filing, authorisation, reimbursement and uptake. Identify the next binding hurdle.",
        "Promising data need not produce approval or commercial demand.",
    ),
    "transactions": Lens(
        r"acqui\w*|merger|takeover|poison pill|tender offer|cash offer|buyout|divest\w*|privati[sz]ation|joint venture|antitrust|competition authority",
        "transaction terms / competition decision / funding disclosure",
        "Distinguish proposal from close. Check conditions, consideration, financing and control rights. Attribute party assertions. A bidder's report of clearance is not an agency order.",
        "Approval, integration costs or financing could offset expected benefits.",
    ),
    "policy": Lens(
        r"monetary|central bank|Fed(?:eral Reserve)?|BO[JEC]|ECB|FOMC|interest rates?|rate cuts?|inflation|CPI|GDP|PCE|labou?r market",
        "statistical release first estimate / central bank statement",
        "Align release vintage, frequency, seasonal adjustment, base and policy horizon. Distinguish levels from changes.",
        "A composition or base effect may reverse a headline signal.",
    ),
    "trade": Lens(
        r"tariffs?|trade (?:war|deal|policy|agreement|barrier)|duties|export (?:control|ban|restriction)|sanction\w*",
        "customs notice effective date exemptions / issuer sourcing",
        "Separate announcement, scope, enforcement, exemptions and pass-through by geography.",
        "Inventory, sourcing shifts or retaliation can delay or reverse transmission.",
    ),
    "recovery": Lens(
        r"liquidat\w*|insolven\w*|bankrupt\w*|break.up value|net asset value|book value",
        "balance sheet book value per share / seniority and obligations",
        "Establish the creditor waterfall, haircuts, disposal costs and shares before estimating residual proceeds.",
        "Book value per share is a comparator, not a guaranteed distribution.",
    ),
    "financing": Lens(
        r"debt|liquidity|refinanc\w*|borrow\w*|credit|bond\w*|dilut\w*|offering|convertible|raising capital",
        "debt maturity schedule / financing terms cash flows",
        "Compare cash availability with maturity, covenants, cost and dilution over the same period.",
        "Facility size may overstate usable liquidity.",
    ),
    "performance": Lens(
        r"earnings|revenue|sales|profit\w*|margin\w*|guidance|cash flow|capex|capital expenditure|EPS",
        "earnings release guidance / segment financial statements",
        "Separate reported, adjusted and constant-currency figures. Match segment, fiscal period and comparator.",
        "Mix, one-offs or working capital can break the link from growth to cash.",
    ),
    "markets": Lens(
        r"volatility|price|stock|valuation|yields?|returns?|investor sentiment|options?|currency|futures|exchange rate",
        "market close benchmark / timestamped catalyst",
        "Compare the same window, exchange and currency against a plausible market or peer baseline.",
        "A common shock may explain co-movement. Do not infer causality from sequence.",
    ),
    "supply": Lens(
        r"production|supply|inventory|inventories|commodit\w*|oil|barrels?|gas|mining|capacity",
        "operating update volumes / industry supply data",
        "Separate capacity, utilisation, shipments, unit economics and realised price.",
        "Inventory or hedging may delay the margin effect.",
    ),
    "adoption": Lens(
        r"product|launch\w*|adopt\w*|artificial intelligence|AI|deployment|partnership|innovation|technolog\w*",
        "issuer launch terms / customer deployment and competitor disclosures",
        "Separate announcement, adoption, usage, conversion and incremental profit.",
        "Cannibalisation or implementation costs may absorb adoption gains.",
    ),
    "governance": Lens(
        r"executives?|CEO|CFO|management (?:change|team|turnover|transition)|board (?:members?|of directors)|succession|resign\w*|appoint\w*|leadership",
        "issuer appointment filing / governance statement",
        "Distinguish appointment and effective dates. Establish remit and binding decisions.",
        "A leadership change alone need not change strategy.",
    ),
    "regulation": Lens(
        r"regulat\w*|ruling|legislat\w*|lawsuit|litigation|court|legal|settlement|approval|compliance",
        "agency order / docket / affected company filing",
        "Check jurisdiction, procedural status, appeal rights and implementation date.",
        "A proposed decision may be delayed, modified or challenged.",
    ),
}
PATTERNS = {
    k: re.compile(rf"\b(?:{v.pattern})\b", re.IGNORECASE) for k, v in LENSES.items()
}
UNCERTAINTY = re.compile(
    r"\b(?:could|might|implications?|likely|prospects?|outlook|risk\w*|forecast\w*|"
    r"future|sustain\w*|offset|despite|amid|diverg\w*|reconcil\w*|versus|trade.off|"
    r"conflict\w*|uncertain\w*|expect\w*|probability|potential|will|would)\b",
    re.IGNORECASE,
)
PRIMARY = {
    "sec_xbrl",
    "publisher_pdf",
    "stats_nz_quarterly",
    "sec_filing",
    "issuer_release",
    "sec_ownership",
    "sec_tender",
    "sec_current_report",
}


def lenses(question):
    return [key for key, regex in PATTERNS.items() if regex.search(question)]


def admissible(passage, cutoff):
    """Exclude even title/URL from downstream planning if date or transport is unsafe."""
    return day(passage.available) <= day(cutoff) and safe_url(passage.url)


def safe_url(value):
    try:
        url = urlsplit(value)
        _ = url.port
        return (
            url.scheme == "https"
            and bool(url.hostname)
            and url.username is None
            and url.password is None
            and not re.search(r"[\s<>\\\x00-\x1f]", value)
        )
    except ValueError:
        return False


def instructions(question):
    return [
        {
            "topic": key,
            "seek": lens.sources,
            "check": lens.check,
            "challenge": lens.counter,
        }
        for key in lenses(question)[:4]
        for lens in [LENSES[key]]
    ]


def matches(need, evidence):
    """Routing leads only. Lexical overlap cannot establish a claim."""
    focus = tokens(need.anchor) | tokens(need.search.query)
    ranked = []
    for pid, p in evidence.items():
        overlap = focus & tokens(p.text)
        if len(overlap) >= min(2, max(1, len(focus))):
            ranked.append((-len(overlap), p.kind not in PRIMARY, pid))
    return [row[-1] for row in sorted(ranked)]


def strategy(question, forward, needs, evidence, *, cutoff):
    """Choose one extra forecast pass only for named, uncertain or interacting effects."""
    weak = [key for key, n in needs.items() if not matches(n, evidence)]
    triggers = []
    if forward:
        triggers.append("requested consequence")
    if UNCERTAINTY.search(question):
        triggers.append("uncertainty or interaction")
    # A dated plan embedded in a premise can matter even if it isn't in an ask.
    if any(
        int(year) > day(cutoff).year for year in re.findall(r"\b(20\d{2})\b", question)
    ):
        triggers.append("later calendar year")
    if len(needs) >= 3 and len(lenses(question)) >= 2:
        triggers.append("multiple channels")
    return {
        "weak_lexical_matches": weak,
        "forecast_triggers": triggers,
        "unresolved_leads": {
            k: gap for k, n in needs.items() if (gap := missing_basis(n, evidence))
        },
        "next_action": "stress competing drivers"
        if triggers
        else "draft and independently check",
    }


def trace(needs, evidence, blocks, review, failures, forward):
    grades = {c.item: c.grade for c in review.checks}
    return {
        key: {
            "anchor": need.anchor if need else key,
            "search": need.search.query if need else None,
            "target": forward.get(key),
            "possible_passages": matches(need, evidence)[:4] if need else [],
            "cited": sorted({pid for c in blocks.get(key, []) for pid in c["pids"]}),
            "calculations": sorted(
                {cid for c in blocks.get(key, []) for cid in c["calculation_ids"]}
            ),
            "compiled_claims": len(blocks.get(key, [])),
            "rendered_lines": [c["line_number"] + 1 for c in blocks.get(key, [])],
            "grade_witness": next(
                (c.witness for c in review.checks if c.item == key), ""
            ),
            "review": grades.get(key, "absent"),
            "defects": failures.get(key, []),
        }
        for key, need in needs.items()
    }


_DEMAND = re.compile(
    r"\b(?:(?:consumer|household)s?[’']? (?:demand|consumption|spending)|"
    r"private consumption|retail sales volumes?)\b",
    re.IGNORECASE,
)
_SPENDING = re.compile(
    r"\b(?:(?:consumer|household)s?[’']? (?:consumption|spending)|"
    r"private consumption|retail sales volumes?)\b",
    re.IGNORECASE,
)
_DEMAND_GAP = "household spending private consumption retail sales volumes"
_OTHER_MEASURES = re.compile(
    r"\b(?:mortgages?|wages?|loans?|inflation|prices?|cpi|employment)\b", re.IGNORECASE
)


def demand_gap(anchor, evidence):
    """Household financing pressures alone are not an observation of real activity."""
    return bool(
        _DEMAND.search(anchor)
        and re.search(r"\b(?:inflation|prices?|cpi)\b", anchor, re.IGNORECASE)
        and not any(_DEMAND.search(p.text) for p in evidence.values())
    )


def missing_basis(need, evidence):
    """A lexical primary hit without both requested measurements is still a search lead."""
    if demand_gap(need.anchor, evidence):
        return _DEMAND_GAP
    rows = [evidence[k] for k in matches(need, evidence) if evidence[k].kind in PRIMARY]
    if not rows:
        return "primary source"
    ask = need.anchor
    if re.search(
        r"(?i)\b(?:how (?:much|far)|ratio|in dollars|percentage points?|basis points?|year.over.year change|contribution to growth)\b",
        ask,
    ):
        values = {
            v
            for r in rows
            for v in re.findall(r"(?i)(?<!\w)(?:[$£€¥])?-?\d[\d,]*(?:\.\d+)?%?", r.text)
            if not re.fullmatch(r"(?:19|20)\d\d", v)
        }
        if len(values) < 2:
            return "comparative table prior period"
    return ""


def followups(needs, evidence, previous, suggestions, question):
    """Reserve an existing search slot for an absent comparator, retaining specialist leads."""
    jobs = {}
    seen = {" ".join(q.casefold().split()) for q in previous}
    suggestions = list(suggestions)
    spending = [job for job in suggestions if _SPENDING.search(job.query)]
    # Do not count an omnibus search spanning several other measures as a
    # focused attempt. Substitute in its slot so other specialist leads survive.
    focused = any(
        len(set(_OTHER_MEASURES.findall(job.query.lower()))) < 2 for job in spending
    )
    if not focused and not any(_SPENDING.search(q) for q in seen):
        for need in needs.values():
            if not demand_gap(need.anchor, evidence):
                continue
            titles = [
                s for s in need.search.titles if s.casefold() in question.casefold()
            ]
            periods = MONTH.findall(question)
            context = " ".join(titles) or question[:92]
            query = " ".join(
                f"{context[:110]} {periods[0] if len(periods) == 1 else ''} {_DEMAND_GAP}".split()
            )[:240]
            jobs[query.casefold()] = need.search.model_copy(
                update={"query": query, "titles": titles, "filing_terms": ""}
            )
            if spending:
                suggestions.remove(spending[0])
            break
    for job in suggestions:
        key = " ".join(job.query.casefold().split())
        if key not in seen:
            jobs.setdefault(key, job)
    for need in needs.values():
        if len(jobs) >= 3:
            break
        gap = missing_basis(need, evidence)
        if not gap or gap == _DEMAND_GAP:
            continue
        labels = lenses(need.anchor + " " + need.question) or lenses(question)
        if not labels and gap == "primary source":
            continue
        suffix = (
            LENSES[labels[0]].sources.split(" / ")[0]
            if gap == "primary source"
            else gap
        )
        # Retain issuer/period context. Never derive a query from a model-supplied financial number.
        title = " ".join(
            t for t in need.search.titles if t.casefold() in question.casefold()
        )
        query = " ".join(f"{title} {suffix} {need.anchor}".split())[:240]
        if query.casefold() not in seen:
            jobs.setdefault(
                query.casefold(), need.search.model_copy(update={"query": query})
            )
    return {j.query: j for j in list(jobs.values())[:3]}


READER_LIMIT = 12000
LINK = re.compile(r"(\[(P\d+)(?:, [^\]\n]+)?\])\(<(https://[^<>\s]+)>\)")


def compact(memo):
    """Preserve claim text and page targets, even for two passages in the same filing."""
    if len(memo) <= READER_LIMIT:
        return memo
    refs = {}

    def replace(match):
        pid, url = match[2], match[3]
        if refs.setdefault(pid, url) != url:
            raise ValueError("Conflicting passage destinations")
        return f"{match[1]}[source-{pid}]"

    body = LINK.sub(replace, memo)
    shorter = (
        body + "\n" + "".join(f"[source-{pid}]: <{url}>\n" for pid, url in refs.items())
    )
    return shorter if len(shorter) < len(memo) else memo


def cited_report(memo):
    if not isinstance(memo, str) or len(memo) > READER_LIMIT:
        return False
    definitions = re.findall(r"(?m)^\[source-(P\d+)\]: <(https://[^<>\s]+)>$", memo)
    references = re.findall(r"\[(P\d+)(?:, [^\]\n]+)?\]\[source-(P\d+)\]", memo)
    if any(not safe_url(t) for t in re.findall(r"\]\(<?(https://[^<>\s]+?)>?\)", memo)):
        return False
    if definitions or references or "[source-" in memo:
        return (
            memo.count("[source-") == len(definitions) + len(references)
            and all(safe_url(url) for _, url in definitions)
            and bool(references)
            and len(dict(definitions)) == len(definitions)
        ) and (
            all(left == right for left, right in references)
            and set(dict(definitions)) == {right for _, right in references}
        )
    return bool(re.search(r"\]\((?:<https://[^<>\s]+>|https://[^<>\s]+)\)", memo))


def retained(previous, blocks, failures):
    """A recheck cannot launder the same unsupported assertion or silently drop verified math."""
    if not previous:
        return
    for problem, originals in previous["unsupported"]:
        item = problem.item
        for original in originals:
            if any(
                " ".join(c["text"].split()).casefold() == original[0]
                and c["citations"] == original[1]
                for c in blocks.get(item, ())
            ):
                if problem.reason not in failures.get("unsupported", ()):
                    failures.setdefault("unsupported", []).append(problem.reason)
                if problem.reason not in failures.get(item, ()):
                    failures.setdefault(item, []).append(problem.reason)
                yield problem
                break
    for item, supported in previous.get("anchors", {}).items():
        revised = blocks.get(item, ())
        for witness, ids in supported:
            if not any(
                witness.casefold() in c["text"].casefold()
                and ids.intersection(c["pids"])
                for c in revised
            ):
                failures.setdefault("preservation", []).append(
                    f"Reviewed factual anchor lost from {item}"
                )
    for item, expected in previous["math"].items():
        now = {cid for c in blocks.get(item, ()) for cid in c["calculation_ids"]}
        if expected - now:
            failures.setdefault("preservation", []).append(
                f"Checked calculation lost from {item}"
            )


def delta(before, after):
    """Record each approved or replaced passage and assertion without storing private reasoning."""

    def identities(items):
        return {
            digest(json_bytes([c["text"], c["citations"], c["calculation_ids"]]))
            for c in items
        }

    return {
        k: {
            "added": sorted(new - old),
            "lost": sorted(old - new),
            "unchanged": len(new & old),
        }
        for k in sorted(set(before) | set(after))
        for old, new in [(identities(before.get(k, ())), identities(after.get(k, ())))]
    }


def protect_claims(review, blocks, failures, *, retain_anchors=False):
    disputed = {c.item for c in review.unsupported_claims}
    wrong = {v.item for v in review.checks if v.grade == "wrong"}
    return {
        "anchors": {
            v.item: [
                (v.witness, set(c["pids"]))
                for c in blocks.get(v.item, ())
                if v.witness in c["text"] and len(v.witness) >= 12 and c["pids"]
            ]
            for v in review.checks
            if retain_anchors
            and v.grade == "partial"
            and v.item not in disputed
            and v.item in failures
            and v.item.startswith("R")
        },
        "unsupported": [
            (
                problem,
                [
                    (" ".join(c["text"].split()).casefold(), c["citations"])
                    for c in blocks.get(problem.item, ())
                    if " ".join(problem.witness.split()).casefold()
                    in " ".join(c["text"].split()).casefold()
                ],
            )
            for problem in review.unsupported_claims
        ],
        "math": {
            key: {cid for claim in claims for cid in claim["calculation_ids"]}
            for key, claims in blocks.items()
            if key in failures and key not in disputed | wrong
        },
    }


def restore_missing(needs, initial, evidence, *, chars=1800):
    """Append only for a lost query, without renumbering surviving citations."""
    for need in needs.values():
        if matches(need, evidence):
            continue
        for pid in matches(need, initial):
            old = initial[pid]
            if old not in evidence.values() and len(old.text) <= chars:
                evidence[f"P{len(evidence) + 1}"] = old
                chars -= len(old.text)
                break


# An answer recalled by the planner must not become the search premise. The
# immutable user question and dated sources remain independently checkable.
AMOUNT = re.compile(
    r"(?:[$£€¥]|\b(?:USD|CAD|EUR|GBP|JPY|CNY|AUD)\b)\s*[+-]?\d[\d,.]*(?:\s*(?:billion|million|trillion|bn|mn))?"
    r"|\b\d+(?:[.,]\d+)*\s*(?:%|per\s?cent|basis points?|bps|shares?|billion|million|trillion|bn|mn)(?![A-Za-z])"
    r"|\b\d+(?:\.\d+)?[ -](?:thirds?|halves|quarters?)\b|\b(?:one|two)[ -]thirds?\b",
    re.IGNORECASE,
)
FUTURE_YEAR = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")
UNSOURCED_COUNT = re.compile(
    r"(?<![\w.])(?:\d{1,3}(?:,\d{3})+|\d{3,}|\d+\.\d+|\d+(?=\s+(?:units?|deliveries|orders?|customers?|stores?|subscribers?|aircraft|vehicles?)\b))(?!\w|\.\d)",
    re.IGNORECASE,
)


def unknown_count(text, question, cutoff):
    """Do not let a model's recalled unit count become the premise of a search."""
    for m in UNSOURCED_COUNT.finditer(text):
        value = m[0]
        if FUTURE_YEAR.fullmatch(value) and value <= cutoff[:4]:
            continue
        if re.search(
            r"(?:\bex(?:hibit)?\.?[- ]|\bitem )$", text[: m.start()], re.IGNORECASE
        ) and re.fullmatch(r"\d{1,2}\.\d{1,2}", value):
            continue
        if not re.search(r"(?<![\w.])" + re.escape(value) + r"(?!\w|[.,]\d)", question):
            return True
    return False


def reporting_period(match, cutoff):
    """An explicit reporting period, such as a December quarter, is not a fraction."""
    if not re.fullmatch(r"(?:19|20)\d\d (?:third|quarter)", match[0], re.IGNORECASE):
        return False
    s = match.string
    if match[0][:4] > cutoff[:4]:
        return False
    if match[0].lower().endswith(" third"):
        return bool(
            re.search(
                r"\b(?:fiscal |calendar |FY ?)$", s[: match.start()], re.IGNORECASE
            )
            and re.match(r"[ -]quarter\b", s[match.end() :], re.IGNORECASE)
        )
    return any(period.end() == match.start() + 4 for period in MONTH.finditer(s))


def ungrounded(text, task):
    q = " ".join(task.question.casefold().split())
    if unknown_count(text, q, task.cutoff):
        return True
    for match in AMOUNT.finditer(text):
        if reporting_period(match, task.cutoff):
            continue
        value = " ".join(match[0].casefold().split())
        if not re.search(r"(?<![\w.])" + re.escape(value) + r"(?![\w.])", q):
            return True
    return any(
        m[0] > task.cutoff[:4] and m[0] not in q for m in FUTURE_YEAR.finditer(text)
    )


def safe_search(job, task, focus=""):
    """Preserve valid issuer clues while dropping unsupported target values."""
    titles = [s for s in job.titles if not ungrounded(s, task)]
    query = job.query
    if ungrounded(query, task):
        lead = focus if focus and focus in task.question else ""
        context = " ".join(titles) + " " + lead
        if not lead or len(lead) < 64:
            context += " " + task.question
        query = " ".join(context.split())[:240]
        if len(query) < 5:
            query = task.question[:240]
    return job.model_copy(
        update={
            "query": query,
            "titles": titles,
            "filing_terms": ""
            if ungrounded(job.filing_terms, task)
            else job.filing_terms,
        }
    )


def scoped(needs, task):
    for key, need in list(needs.items()):
        text = need.question
        if ungrounded(text, task):
            text = ("Answer the original request about " + need.anchor)[:340]
        needs[key] = need.model_copy(
            update={
                "search": safe_search(need.search, task, need.anchor),
                "question": text,
            }
        )
