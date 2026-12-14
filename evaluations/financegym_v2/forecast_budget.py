"""Spend one bounded follow-up on missing evidence or examine the existing evidence more deeply."""

import re

from . import research_policy as policy
from .model_meter import ASTRA_63, reservation_cost


def review_reserve(evidence):
    """Protect the next review at planning time. Preflight its actual size again."""
    # A 30-minute write and 1,700 output tokens. Short briefs have a smaller
    # reviewer packet. Never rely on a cache hit for an authorisation.
    chars = sum(len(row.text) for row in evidence.values())
    estimate = min(16000, max(3800, 2700 + chars // 2))
    return reservation_cost(estimate, 1700, ASTRA_63)


FORECAST = re.compile(
    r"\b(will|should|likely|expect\w*|outlook|forecast\w*|next|rebound|accelerat\w*|slowdown|improv\w*|guidance|sustain\w*|risk\w*|prospects?)\b",
    re.IGNORECASE,
)
QUANT = re.compile(
    r"(?:[$£€¥]\s*\d|\d[\d,.]*\s*(?:%|percent\b|basis points|million|billion|thousand))",
    re.IGNORECASE,
)
# Prompts do not expose these rules as financial facts. A candidate must still
# survive admission, citation checks and independent review.
TOPICS = (
    (
        r"infrastructure|iaas",
        r"infrastructure|iaas",
        r"\b(?:up|grew|down|rose|fell|increased|declined|growth of)\s+(?:by )?\d+(?:\.\d+)?\s*(?:%|percent)",
    ),
    (
        r"comparable[ -](?:store[ -])?sales|same.store sales",
        r"comparable (?:store )?sales|same.store sales",
        r"\d(?:\.\d+)?\s*(?:%|percent)",
    ),
    (r"bookings|order intake", r"net bookings|order intake|new orders", r"\d[,.]?\d*"),
    (
        r"operating margin",
        r"operating margin|operating profit|operating income",
        r"\d[,.]?\d*",
    ),
    (
        r"(?:acquisition|merger|deal|purchase|closing)\b",
        r"clos(?:ing|e)|complet\w*",
        r"20\d\d|months?|quarter|regulatory (?:approvals?|clearance)",
    ),
    (
        r"\b(?:inflation|central bank|policy rate|rate cut|interest rates?)\b",
        r"core|services inflation|target range|bank rate|policy rate",
        r"\d(?:\.\d+)?\s*(?:%|percent)",
    ),
)
CONDITION = re.compile(
    r"\b(?:capacity|ramp\w*|constraint\w*|delay\w*|approval\w*|authori[sz]\w*|conversion|investment|order\w*|backlog|inventory|utili[sz]ation|traffic|mix|pricing|demand|wage\w*|inflation|employment|outlook|guidance|expect\w*)\b",
    re.IGNORECASE,
)
CONTRAST = re.compile(
    r"\b(?:but|however|despite|although|offset\w*|while|uncertain\w*|headwind\w*|risk\w*|constrain\w*|delay\w*|pressure)\b",
    re.IGNORECASE,
)


def measured(p, metric, measure):
    """A growth ambition somewhere on the same page is not a historical reading."""
    return any(
        re.search(measure, p.text[m.start() : m.end() + 110], re.IGNORECASE)
        for m in re.finditer(metric, p.text, re.IGNORECASE)
    )


def deal_background(question, passage):
    """Filter snippets about homonymous places and objects in a corporate deal search."""
    if passage.kind != "wikimedia_revision" or not re.search(
        r"\b(?:acquisition|merger|buyout|takeover|transaction|acquiring)\b",
        question,
        re.IGNORECASE,
    ):
        return True
    return bool(
        re.search(
            r"\b(?:merg\w+|acquir\w+|acquisition|buyout|takeover|shareholders?|stockholders?|antitrust|regulat\w+|corporat\w+|subsidiar\w+|investors?|brand[s]?|revenue[s]?|profit[s]?|valuation|securities|billion|company|companies|shares|FTC|CMA)\b",
            passage.text,
            re.IGNORECASE,
        )
    )


def companion_rows(question, visible, candidates, cutoff, room):
    """Keep missing components of a reported total from the same dated release."""
    history = question.partition("?")[0]
    periods = set(quarter_label(history))
    if len(periods) > 1:
        return []
    selectors = []
    if re.search(r"\b(?:postpaid|wireless)\b", question, re.IGNORECASE) and re.search(
        r"\b(?:phone|handset)s?\b", question, re.IGNORECASE
    ):
        for segment in ("consumer", "business"):
            selectors.append(
                re.compile(
                    rf"\b{segment}\b.{{0,165}}?(?:"
                    r"\b\d[\d,]* (?:wireless )?(?:retail )?(?:postpaid )?(?:phone|handset) net (?:add\w*|loss\w*)"
                    r"|(?:phone|handset) net (?:add\w*|loss\w*).{0,35}?\d[\d,]*)",
                    re.IGNORECASE,
                )
            )
    if re.search(
        r"\b(?:basket|ticket|transaction size|order value)\b", question, re.IGNORECASE
    ):
        selectors.append(
            re.compile(
                r"\b(?:average unit (?:retail|price)|unit pric\w*|AUR|average selling price)\w*"
                r".{0,105}\b(?:units?|items?|pieces) per (?:transaction|purchase|order)\b",
                re.IGNORECASE,
            )
        )
    if not selectors:
        return []

    def edition(p):
        return p.edition, p.available, p.kind, p.publisher, p.title

    eligible = {
        edition(p)
        for p in visible
        if (p.kind in policy.PRIMARY or p.kind == "wayback")
        and policy.admissible(p, cutoff)
    }
    selected = []
    for pattern in selectors:
        if any(pattern.search(p.text) for p in (*visible, *selected)):
            continue
        options = []
        for p in candidates:
            if (
                edition(p) not in eligible
                or not policy.admissible(p, cutoff)
                or len(p.text) > room
                or not pattern.search(p.text)
            ):
                continue
            body = set(quarter_label(p.text))
            observed = body or set(quarter_label(p.title))
            if periods and observed != periods:
                continue
            options.append((bool(periods & body), p))
        if options:
            _, best = max(
                options,
                key=lambda pair: (
                    pair[0],
                    pair[1].kind in policy.PRIMARY,
                    pair[1].available,
                    -len(pair[1].text),
                    pair[1].url,
                    pair[1].text,
                ),
            )
            selected.append(best)
            room -= len(best.text)
            if len(selected) == 2:
                break
    return selected


def comparisons(question, evidence, candidates, cutoff):
    """Bring back a small number of dated comparator rows lost to general ranking."""
    specs = [
        (metric, measure)
        for topic, metric, measure in TOPICS
        if re.search(topic, question, re.IGNORECASE)
    ]
    if not evidence:
        return []
    visible = list(evidence.values())
    candidates = list(candidates)
    added = companion_rows(question, visible, candidates, cutoff, 1650)
    if len(added) == 2 or not specs:
        return added
    editions = {p.edition for p in visible}
    anchors = policy.tokens(question)
    # Require an issuer or subject named in the source when taking a different edition.
    distinctive = {
        x
        for x in anchors
        if len(x) > 3
        and x.isalpha()
        and x
        not in {
            "quarter",
            "quarterly",
            "report",
            "fiscal",
            "results",
            "result",
            "fourth",
            "third",
            "second",
            "first",
            "guidance",
            "sales",
            "revenue",
            "share",
            "earnings",
            "growth",
            "income",
            "financial",
            "year",
            "operating",
            "margin",
            "performance",
            "forecast",
            "economic",
            "statement",
            "press",
            "release",
            "annual",
        }
    }
    room = 1650 - sum(len(p.text) for p in added)
    for metric, measure in specs:
        if any(
            measured(p, metric, measure)
            for p in (*visible, *added)
            if p.kind != "wikimedia_revision"
        ):
            continue
        pool = [
            p
            for p in candidates
            if p.kind != "wikimedia_revision"
            and len(p.text) <= room
            and policy.admissible(p, cutoff)
            and (
                p.edition in editions
                or distinctive & policy.tokens(p.title + " " + p.publisher)
            )
            and measured(p, metric, measure)
        ]
        if pool:
            pick = max(
                pool,
                key=lambda p: (
                    p.available,
                    p.kind in policy.PRIMARY,
                    len(anchors & policy.tokens(p.text)),
                    -len(p.text),
                    p.edition,
                    p.locator,
                    p.text,
                ),
            )
            added.append(pick)
            room -= len(pick.text)
            if len(added) == 2:
                break
    return added


def timing_gap(question, evidence):
    """A target closing date is not a schedule for obtaining approvals."""
    if not (
        re.search(
            r"\b(?:acquisition|merger|purchase|takeover|buyout)\b",
            question,
            re.IGNORECASE,
        )
        and re.search(
            r"\b(?:clos\w+|complet\w+|timing|delays?)\b", question, re.IGNORECASE
        )
    ):
        return False
    return not any(
        p.kind != "wikimedia_revision"
        and re.search(
            r"\b(?:vote|hearing|trial|waiting period|statutory period|regulatory (?:deadline|review)|review period|shareholder meeting)\b.{0,105}\b(?:\d{1,3} (?:business |calendar )?(?:days?|weeks?|months?)|[A-Z][a-z]+ \d{1,2},? 20\d\d)\b",
            p.text,
            re.IGNORECASE,
        )
        for p in evidence.values()
    )


def quarter_label(text):
    """Match explicit quarter and year pairs without inferring a fiscal convention."""
    for m in re.finditer(
        r"\b(?:Q([1-4])|(first|second|third|fourth)[ -]quarter)\s+(?:of\s+)?"
        r"(?:(?:fiscal(?: year)?|FY)\s*)?(20\d\d)\b",
        text,
        re.IGNORECASE,
    ):
        number = (
            int(m[1])
            if m[1]
            else ("first", "second", "third", "fourth").index(m[2].lower()) + 1
        )
        yield int(m[3]), number


def growth_comparison(question, rule=None):
    """Distinguish the base of a growth rate from the test for its acceleration."""
    if rule is not None:
        return None
    history, sep, outlook = question.partition("?")
    if not sep or not (
        re.search(r"\bgrowth\b", outlook, re.IGNORECASE)
        and re.search(
            r"\b(?:year[ -]over[ -]year|annual|yoy)\b", outlook, re.IGNORECASE
        )
        and re.search(
            r"\b(?:accelerat\w*|decelerat\w*|slow\w*|lower|higher|faster)\b",
            outlook,
            re.IGNORECASE,
        )
    ):
        return None
    # Leave an explicit hurdle or a comparison with last year's rate alone.
    if re.search(
        r"%|\b(?:compared|versus|relative to|vs|than|prior[ -]year|last year|year[ -]ago|year[ -]earlier|guidance|threshold)\b",
        outlook,
        re.IGNORECASE,
    ):
        return None
    anchor = list(quarter_label(history))
    quarters = re.findall(
        r"\b(?:Q([1-4])|(first|second|third|fourth)[ -]quarter)\b",
        outlook,
        re.IGNORECASE,
    )
    if len(anchor) != 1 or len(quarters) != 1:
        return None
    year, prior = anchor[0]
    code, ordinal = quarters[0]
    target = (
        int(code)
        if code
        else ("first", "second", "third", "fourth").index(ordinal.lower()) + 1
    )
    years = re.findall(r"\b20\d\d\b", outlook)
    if target != prior % 4 + 1 or (years and years != [str(year + int(prior == 4))]):
        return None
    return (
        f"Compare Q{target} year-over-year growth with Q{prior} year-over-year growth "
        "for the same metric and scope. Cite the latest reported growth rate. "
        "Last year's sales are the denominator of a growth rate. Last year's growth "
        "rate is a separate comparison. State both readings if ambiguous. Use the latest "
        "quarter's growth rate to test the call and its reversal. A tie rules out "
        "both acceleration and a slowdown. Keep the user's forecast wording as the anchor."
    )


def check_growth_reversal(context, blocks, issues):
    """Check the same growth comparison in the answer, scenarios and reversal."""
    guide = context.get("growth_comparison", "")
    match = re.match(r"Compare Q[1-4] year-over-year growth with Q([1-4])\b", guide)
    if not match:
        return
    prior = int(match[1])
    ordinal = ("first", "second", "third", "fourth")[prior - 1]
    basis = (
        rf"\b(?:Q{prior}|(?:{ordinal}|prior|last|preceding|latest|previous|reported|current)"
        r"[ -]quarter)\b"
    )
    rate = r"\d+(?:\.\d+)?\s*%"
    old_hurdle = (
        r"\b(?:above|below|exceed\w*|beat\w*|clear\w*|match\w*|against|than|versus)"
        r"\s+(?:the )?(?:prior[ -]year|year[ -]earlier|year[ -]ago|last year)"
        rf"(?:['’]s)?\s+{rate}"
    )
    forward = context.get("question", "").partition("?")[2]
    forecast_items = {
        k
        for k, need in context.get("needs", {}).items()
        if need.get("anchor") and need["anchor"] in forward
    }
    for item in sorted({"base_case", "alternative", "reversal"} | forecast_items):
        texts = [claim["text"].lower() for claim in blocks.get(item, ())]
        body = " ".join(texts)
        if not re.search(old_hurdle, body):
            continue
        # A mention of the *target* quarter does not establish the baseline.
        without_old = re.sub(old_hurdle, "", body)
        if not re.search(
            rf"{basis}.{{0,45}}?{rate}|{rate}.{{0,35}}?{basis}",
            without_old,
            re.IGNORECASE,
        ):
            issues.setdefault(item, []).append(
                f"The {item} comparison uses a year-ago rate as its hurdle. Check it "
                f"against Q{prior} growth on the same basis, including a tie."
            )


def missing_report_period(question, passages):
    # Restrict this check to the historical part before a prospective question.
    history = re.split(
        r"[?]|\b(?:will|would|likely|expect|forecast|outlook|next)\b",
        question,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    if not re.search(
        r"\b(?:growth|margin|revenue|sales|earnings|profit|volumes?|income|results)\b",
        history,
        re.IGNORECASE,
    ):
        return False
    required = set(quarter_label(history))
    if not required:
        return False
    for p in passages:
        if not QUANT.search(p.text):
            continue
        if re.search(
            r"\b(?:guidance|forecast|outlook|expects?)\b", p.text, re.IGNORECASE
        ) and not re.search(
            r"\b(?:reported|increased|decreased|grew|fell|was|were|rose)\b",
            p.text,
            re.IGNORECASE,
        ):
            continue
        required.difference_update(quarter_label(p.title + " " + p.text))
    return bool(required)


def decide(question, needs, evidence, cutoff, extra):
    """This route sees only dated information. Neither outcomes nor grading keys enter."""
    clean = {
        k: v
        for k, v in evidence.items()
        if policy.admissible(v, cutoff) and v.kind != "wikimedia_revision"
    }
    gaps = [
        k
        for k, n in needs.items()
        if not policy.matches(n, clean) or policy.missing_basis(n, clean)
    ]
    direct = {
        k: p
        for k, p in clean.items()
        if p.kind in policy.PRIMARY or p.kind == "wayback"
    }
    figures = [k for k, p in direct.items() if QUANT.search(p.text)]
    drivers = [k for k, p in direct.items() if CONDITION.search(p.text)]
    contrary = [k for k, p in direct.items() if CONTRAST.search(p.text)]
    asks = bool(FORECAST.search(question))
    missing = []
    if missing_report_period(question, direct.values()):
        missing.append("dated reporting period")
    if timing_gap(question, clean):
        missing.append("approval timing")
    # A growth comparison requires an observed baseline. Annual guidance
    # and several copies of a single quarterly release are insufficient.
    basis = re.search(
        r"\b(?:recovery|accelerat\w*|slow\w*|sequential\w*|rebound\w*|improv\w*)\b",
        question,
        re.IGNORECASE,
    ) and re.search(
        r"\b(?:revenue|earnings|sales|margin|orders|income|bookings|profit)\b",
        question,
        re.IGNORECASE,
    )
    if basis:
        periods = set()
        names = ("first", "second", "third", "fourth")
        for row in direct.values():
            if QUANT.search(row.text):
                periods.update(
                    int(m[1]) if m[1] else names.index(m[2].lower()) + 1
                    for m in re.finditer(
                        r"\b(?:Q([1-4])|(first|second|third|fourth)[- ]quarter)\b",
                        row.text,
                        re.IGNORECASE,
                    )
                )
        if len(periods) < 2:
            missing.append("previous quarter")
    if re.search(
        r"\b(?:backlog|remaining performance obligations?|cRPO|guidance)\b",
        question,
        re.IGNORECASE,
    ) and not any(
        re.search(
            r"\b(?:Q[1-4]|(?:first|second|third|fourth) quarter)\b.{0,75}\b(?:guidance|expects|outlook)\b",
            row.text,
            re.IGNORECASE,
        )
        and QUANT.search(row.text)
        for row in direct.values()
    ):
        missing.append("quarterly outlook")
    for topic, metric, measure in TOPICS:
        if re.search(topic, question, re.IGNORECASE) and not any(
            measured(p, metric, measure) for p in direct.values()
        ):
            missing.append("requested comparison")
    uncertain = bool(gaps or missing or len(figures) < 2 or not drivers or not contrary)
    # An explicit, safe, unresolved query can still add value even if there
    # are many numerical excerpts. Do not suppress an important factual search.
    if not asks:
        action = "research" if extra else "draft"
    elif extra and (uncertain or len({p.edition for p in direct.values()}) < 2):
        action = "search"
    else:
        action = "reason"
    return {
        "action": action,
        "weak_needs": gaps,
        "comparison_missing": bool(missing),
        "quantitative_passages": len(figures),
        "driver_passages": len(drivers),
        "contrary_candidates": len(contrary),
        "proposed_queries": len(extra),
        "effort": "medium" if action == "reason" else "low",
    }


GUIDE = """Before choosing the direction compare two concrete paths on the same basis. Start with the last relevant level or rate, its comparison period and a plausible persistence case. State which dated fact shifts the odds and which opposing signal matters most. Give greater weight to direct, timely evidence about the requested metric than to general commentary or repeated coverage of the same fact.
Distinguish demand, orders, conversion to revenue, and profitability. After a sharp move, check whether a low or high base changes the hurdle. Distinguish temporary deferrals from cancellations. A persistent constraint alone cannot prove deceleration. Seek a change relative to the comparison period and test management's claims against the contrary evidence. For a closing forecast compare time to clear the slowest hurdle with time remaining.
For a change in growth, test two hurdles. What movement is needed to beat the comparator and why would the next data differ from the current period? A strong current level alone says little about further acceleration. For operating leverage separate volume, realised price and fixed cost absorption. Assess guidance for the exact period before using a run rate. For a policy decision weigh changes since the last vote.
Give a preferred direction by the specified horizon when defensible, explain the uncertainty and name a leading indicator that would reverse it before the outcome. Do not use the target itself as its own predictor. If evidence cannot rank the alternatives, give a decision under a stated assumption and identify the missing discriminator. Never invent odds, numbers or dates."""

WEIGH = """
For each hypothesis rank the two outcomes first. In call cite the best leading
observation, explain why it outweighs the rival and state the assumption. In
countercase cite the strongest competing observation and an early way to tell.
For balance.primary select exactly one ID cited by call. For balance.contrary
select exactly one ID cited by countercase. When citing multiple passages choose
the most probative one for each side. Use a conditional verb like "would" on
both sides. Use the question marker only for a literal in the question, never
for a synonymous period. Spell out a period in words if the figure is not needed.
Use observed only for a measured fact, guidance for management expectations,
proxy for an indirect indicator and assumption for a conditional mechanism without
a direct signal. Classify the largest remaining uncertainty. If the two paths
share one source, treat that dependence as a limitation. Confidence describes the
forecast, not the accuracy of the latest reported number. Keep confidence low
when the sign turns on rounding or a disputed assumption. Prefer the exact
period and precision in a table to a rounded headline. If there is no usable
evidence omit the proposal. Return a single hypothesis per requested comparison.
"""

DECIDE = """
Give the reader the preferred outcome first in the answer and in the base case.
Test the specialist's ranking independently. Say which observation dominates and
why on the specific comparison. Confidence is a judgement. Never cite a balance
label or treat two passages from the same release as corroboration. Distinguish
an adverse level from a worsening trend. If conviction is low but a direction is
supported, specify it, the assumption, its strongest contrary fact and an early
reversal test. If neither direction is defensible say precisely what is missing.
For timing weigh the stated schedule and observed progress before inferring delay
from generic approval risks. For a growth threshold compare last year's base,
the target period and any forward guidance. For a close numerical call avoid
using a rounded tie to infer direction.
"""


def specialist_packet(context):
    """Spend the specialist's context on the decision and its counterevidence.

    The writer and reviewer keep the full packet. Never cut a table, use titles
    as observations, or pass a calculation without all of its original evidence.
    """
    rows = context["passages"]
    forward = context.get("forward_obligations", {})
    packet = {
        k: v
        for k, v in context.items()
        if k
        in {
            "question",
            "cutoff",
            "comparison_rule",
            "forward_obligations",
            "closing_decision",
            "growth_comparison",
            "annual_price_comparison",
            "projection_columns",
            "policy_comparator",
            "decision_to_assess",
            "comparison_check",
            "timing_check",
            "calculations",
        }
    }
    packet["needs"] = {key: n["anchor"] for key, n in context["needs"].items()}
    if len(rows) <= 10:
        return {**packet, "passages": rows}

    words = policy.tokens(" ".join(forward.values()) or context["question"])
    topic = policy.tokens(context["question"])
    preferred = set()
    for value in context.get("calculations", {}).values():
        preferred.update(value["evidence_ids"])
    for name in ("annual_price_comparison", "projection_columns", "policy_comparator"):
        preferred.update(re.findall(r"\bP[1-9]\d*\b", str(context.get(name, {}))))
    # Bring the strongest dated passage for each side of a decision into
    # the specialist's packet. These are leads from the existing evidence.
    paired = context.get("paired_readings_to_check_if_material", {})
    for ids in paired.values():
        preferred.update(ids[:1])
    leads = context.get("evidence_leads_to_verify", {})
    for key in forward:
        preferred.update(leads.get(key, [])[:2])

    def priority(key):
        row = rows[key]
        text = row["text"]
        terms = policy.tokens(text)
        return (
            3 * len(words & terms)
            + len(topic & terms)
            + 2 * (row["kind"] in policy.PRIMARY)
            + bool(QUANT.search(text))
            + bool(CONDITION.search(text))
        )

    ranked = sorted(rows, key=priority, reverse=True)
    for role in (CONTRAST, CONDITION, QUANT):
        preferred.update([k for k in ranked if role.search(rows[k]["text"])][:2])
    if "closing_decision" in packet:
        for pattern in (
            r"clos(?:ing|e)|complet\w*",
            r"vot\w*|approv\w*|regulat\w*|antitrust",
        ):
            preferred.update(
                [
                    k
                    for k in ranked
                    if re.search(pattern, rows[k]["text"], re.IGNORECASE)
                ][:2]
            )
    # Preserve the leading text of more than one source where possible.
    editions = set()
    for key in ranked:
        if rows[key]["edition"] not in editions and len(editions) < 3:
            preferred.add(key)
            editions.add(rows[key]["edition"])
    selected = set(rows) & preferred
    for key in ranked:
        if len(selected) >= 9:
            break
        selected.add(key)
    packet["passages"] = {pid: row for pid, row in rows.items() if pid in selected}
    return packet


RANKING = """
Answer the precise event in the question first. Use one hypothesis unless there
are separate forecast targets. In the first sentence of call say which path you
would favour at the cutoff, then why it is more likely on balance. In countercase
explain the strongest opposing fact and what observable signal would change the
ordering. Use at most 45 words per side. Use a short exact quote for each signal.
Keep the direction separate from its release date and arithmetic. Prefer concise
qualitative comparisons when a number would need several extra citations. Copy
one contiguous phrase from each side, including the complete relevant figure.
Each side must be conditional. Classify both signals and the main uncertainty.
A shared edition counts once. If no path has an evidential edge, identify the
missing discriminator and the assumption under which a direction holds. No invented odds.
For deadlines weigh the progress already observed and the remaining critical path.
A later completion counts as missing the deadline. A timetable is evidence of intent,
not a guarantee. Do not make on-time approval itself the premise for predicting an
on-time close. A tentative lean can be justified without a precise approval date.
"""
