"""Small, dated evidence index for multi-part decisions. A lead is not proof."""

import re

from .research_policy import PRIMARY, admissible

# Match the requested decision before highlighting a candidate passage. The labels
# are questions to check against the full excerpt, not generated assertions.
TRADE_BALANCE = r"(?:merchandise|goods|services|external)?\s*trade (?:balance|deficit|surplus)|balance of trade"
TRADE_CHECKS = (
    (
        "What changed in volumes and prices?",
        r"(?:imports?|exports?|shipments?).{0,120}(?:in volume|real terms|prices?)|(?:in volume terms|real import|real export)",
    ),
    (
        "Which movements might be temporary?",
        r"(?:one[- ]time|transfers? of|transfersof|timing of|unusual|temporary|reversal|volatile|after (?:decreasing|increasing|rising|falling))",
    ),
    (
        "Did both sides of the balance move?",
        r"(?:exports?.{0,135}imports?|imports?.{0,135}exports?|balances? goods)",
    ),
)
PAIRS = (
    (TRADE_BALANCE, TRADE_CHECKS),
    (
        r"payrolls?|unemployment|jobs? report|labou?r market",
        (
            (
                "How did earlier readings change?",
                r"revised (?:down|up)|months? combined",
            ),
            (
                "Did pay signal the same trend?",
                r"average hourly earnings.{0,145}(?:rose|edged|fell|increased|decreased|changed|unchanged)",
            ),
            (
                "What did the household survey show?",
                r"unemployment rate.{0,100}(?:percent|%)",
            ),
        ),
    ),
    (
        r"central bank|federal reserve|bank rate|monetary policy|fed|interest rates?|rate cuts?|rate hikes?|repo rate|FOMC|bank of england",
        (
            (
                "Which rate and vote applied at the cutoff?",
                r"(?:committee|FOMC) (?:decided|voted|agreed) to.{0,95}(?:target range|bank rate|repo rate)|voted (?:by|unanimously).{0,105}(?:interest rate|Bank Rate)|repo rate.{0,64}per cent",
            ),
            (
                "Which underlying prices might change that view?",
                r"services (?:CPI )?(?:price )?inflation|index for shelter|excluding food and energy|less food and energy",
            ),
        ),
    ),
    (
        r"acquisition|merger|buyout|takeover|purchase|closing|offer for|regulatory (?:approval|hurdles)",
        (
            (
                "When is completion expected?",
                r"(?:expected|anticipate[ds]?|scheduled|intend[s]?).{0,65}(?:clos(?:e|ing)|complet)|(?:clos(?:e|ing)|complet\w*).{0,65}(?:expected|anticipat|scheduled)",
            ),
            (
                "Which condition can delay completion?",
                r"conditions? to (?:clos|complet)|regulatory approval|shareholder approval|arbitration|clearance",
            ),
            (
                "When could benefits turn into cash?",
                r"cost savings|synerg|integration costs?|costs? to achieve",
            ),
        ),
    ),
    (
        r"loan losses|provisions?|regulatory capital|capital (?:ratios?|position)|credit losses",
        (
            (
                "Which rules or buffers apply?",
                r"large bank category|minimum capital|capital requirement|regulatory threshold",
            ),
            (
                "How does the provision compare with reserves?",
                r"allowance for (?:loan|credit)|reserve coverage|loss allowance",
            ),
            (
                "What is changing in underlying credit?",
                r"charge.offs?|non.performing|past.due|delinquency|criticized loans",
            ),
        ),
    ),
    (
        r"comparable[ -](?:store[ -])?sales|same.store sales|discretionary spending|traffic|renewals?|membership",
        (
            (
                "Did volume or price drive the change?",
                r"transactions?|customer traffic|average ticket|basket size|number of visits|shopping frequency",
            ),
            (
                "What is the matching period and scope?",
                r"comparable (?:store )?sales|same.store sales|renewal rate",
            ),
        ),
    ),
    (
        r"guidance|bookings|contracts?|backlogs?|growth outlook|growth rate",
        (
            (
                "Which part is a commitment rather than revenue?",
                r"net bookings|backlog|remaining performance obligations|contract value|order intake",
            ),
            (
                "What period and basis does guidance cover?",
                r"guidance|revenue outlook|expects? (?:total |net )?(?:revenues?|sales)",
            ),
        ),
    ),
    (
        r"insider|selling pressure|stock sales?|trading plan",
        (
            (
                "What remains after the reported trade?",
                r"Reported balance after this transaction",
            ),
            ("What does the filing say about timing?", r"trading plan|rule 10b5.1"),
        ),
    ),
)


def leads(question, evidence, cutoff):
    """Return identifiers only. The search and verification budgets are unchanged."""
    ranked = sorted(
        (
            (pid, p)
            for pid, p in evidence.items()
            if p.kind != "wikimedia_revision" and admissible(p, cutoff)
        ),
        key=lambda pair: (pair[1].available, pair[1].kind in PRIMARY),
        reverse=True,
    )
    checks = {}
    for trigger, specs in PAIRS:
        if not re.search(r"\b(?:" + trigger + r")\b", question, re.IGNORECASE):
            continue
        for label, terms in specs:
            candidates = [
                key
                for key, p in ranked
                if re.search(terms, p.text, re.IGNORECASE) and re.search(r"\d", p.text)
            ]
            if candidates:
                checks[label] = candidates[:2]
            if len(checks) >= 5:
                return checks
    return checks


def closing_decision(question):
    """Separate the probability of meeting a transaction deadline from eventual approval."""
    if not (
        re.search(
            r"\b(?:acqui\w+|merger|buyout|takeover|deal|combination|spin[- ]?off|divestiture)\b",
            question,
            re.IGNORECASE,
        )
        and re.search(
            r"\b(?:will|likely|could|expect\w*|chances?)\b[^?!.]{0,145}\b(?:clos(?:e|ing)|complet\w*)\b[^?!.]{0,90}\b(?:by|before|within|on time)\b",
            question,
            re.IGNORECASE,
        )
    ):
        return {}
    return {
        "decision": "Is legal completion by the stated deadline more likely than missing it?",
        "evidence": "Compare the dated timetable with the slowest unresolved condition. Seek vote dates, review stages and financing. Distinguish parallel steps from sequential ones.",
        "answer": "Lead with the better-supported outcome at the cutoff and a reason, even if confidence is low. An issuer target and a scenario assuming timely approvals do not by themselves rank the paths. If evidence is evenly balanced, say so and identify the deciding signal.",
        "review": "Check that a planning assumption is not graded as a prediction. Flag a conclusion that contradicts its own ranking or only predicts eventual completion.",
    }


def forecast_focus(question):
    """Match the economic endpoint, not a necessary intermediate milestone."""
    if re.search(
        r"\b(?:acqui\w+|merger|buyout|takeover|purchase|deal|combination|spin[- ]?off|divestiture)\b",
        question,
        re.IGNORECASE,
    ) and re.search(
        r"\b(?:clos\w*|complet\w*|timing|timetable|timeframe|delay\w*)\b",
        question,
        re.IGNORECASE,
    ):
        return (
            "Assess the likelihood of closing within the relevant window separately from eventual clearance. "
            "Seek a dated timetable for the slowest unresolved step. Compare the time it could take with the "
            "window left for closing. Identify one signal of delay. A planning buffer alone cannot rank the two paths. "
            "Do not infer a deadline from the cutoff."
        )
    if re.search(rf"\b(?:{TRADE_BALANCE})\b", question, re.IGNORECASE) and re.search(
        r"\b(?:will|likely|next|expect\w*|forecast\w*)\b", question, re.IGNORECASE
    ):
        return (
            "Compare persistence and reversal with the last observed trade balance. Treat the amount needed to flip its sign "
            "as a threshold, not evidence of probability. Seek a prior reversal, repeated ordering, timing of exceptional shipments, "
            "price movements or import momentum. Explain which of these dated signals makes a move beyond that threshold "
            "more or less plausible. Do not assume every other flow is fixed without saying why. Distinguish a conditional "
            "calculation from the preferred outcome. If neither path has support, name the missing observation."
        )
    if re.search(r"\bmargins?\b", question, re.IGNORECASE) and re.search(
        r"\b(?:next|outlook|will|expect\w*|likely)\b", question, re.IGNORECASE
    ):
        return (
            "Seek the requested business unit's sales, costs and margin on the same accounting basis for the "
            "comparison period. Look for a dated change in price, mix, volume or cost that can move that margin. "
            "A group result or a definition of margin cannot establish the direction of a segment's margin."
        )
    if re.search(
        r"\b(?:accelerat\w*|rebound|growth rate|faster|slower|improve\w*)\b",
        question,
        re.IGNORECASE,
    ):
        return (
            "Seek the prior comparison period and a dated constraint or catalyst. Distinguish a rising level from a faster growth rate. "
            "For contracts or orders, check how much can turn into revenue by the deadline. "
            "For a rebound, compare directly with the previous period in words. A rounded headline is not an exact threshold. "
            "Rank the two paths when the evidence permits. State the material assumption and what would falsify it."
        )
    return ""


def timing_review(question, blocks):
    """Bring a potential non-answer to the reviewer without manufacturing a call."""
    if not closing_decision(question):
        return {}
    text = " ".join(c["text"] for c in blocks.get("base_case", []))
    if not text:
        return {}
    caution = re.search(
        r"\b(?:eventual(?:ly)?|planning (?:case|assumption)|(?:remains?|is) unresolved|"
        r"unranked|neither\b[^.!?]{1,115}\bnor\b[^.!?]{0,48}\b(?:better supported|favou?red)|"
        r"neither (?:deadline |completion )?(?:outcome|path|side) (?:leads|is favo[u]?red)|"
        r"(?:would be|is) favo[u]?red (?:only )?if|equally (?:likely|plausible)|"
        r"no basis to|cannot (?:rank|establish|favo[u]?r)|do(?:es)? not (?:establish|favo[u]?r)|"
        r"if (?:all |the )?(?:conditions|approvals|reviews|votes) (?:clear|fit|arrive))\b",
        text,
        re.IGNORECASE,
    )
    rank = re.search(
        r"\b(?:likely|unlikely|lean(?:s|ing)?|favou?r(?:s|ed)?|expect(?:s|ed)?|"
        r"on balance|base case|probably|more probable)\b",
        text,
        re.IGNORECASE,
    )
    if rank and not caution:
        return {}
    return {
        "base_case": (
            "Check whether the report ranks meeting this deadline versus missing it. "
            "An eventual approval or a scenario conditional on timely approval alone cannot answer that question. "
            "Check for a dated milestone, relative importance of the remaining steps and the strongest contrary fact. "
            "If an edge is defensible, ask for the direction explicitly. If not, require the precise missing discriminator "
            "and testable conditional paths. Do not force certainty or invent review durations."
        )
    }
