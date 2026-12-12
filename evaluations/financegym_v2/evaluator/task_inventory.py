"""Attach analyst notes to the pinned public release for diagnostic use only."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from evaluations.financegym import runner

from .. import consequences, coverage, financial_drivers
from .. import research_policy as policy
from ..evidence import ROOT, digest

NOTES = ROOT / "evaluator/task-notes.txt"
PIN = "cec59c1d203a093637fa5b7e628d09875147388257e8a1cbde2d10f342c2cf24"
TOPICS = {
    "earnings": r"EPS|earnings|quarterly results",
    "revenue / profitability": r"sales|revenue\w*|margins?|profit\w*|income|EBITDA",
    "valuation": r"valuations?|P/[BE]|multiples?|target prices?|price targets?|discount\w*|premium",
    "capex": r"capex|capital (?:expenditure\w*|spending|investment\w*)",
    "inflation": r"inflation\w*|CPI|PCE|price index|disinflation",
    "monetary": r"central bank|monetary|rate (?:cuts?|hikes?|decisions?)|interest rates?|Fed|FOMC|ECB|BoJ|RBA|BoE",
    "tariffs": r"tariffs?|duties|levies",
    "international trade": r"trade|imports?|exports?|cross.border|tariffs?",
    "supply chain": r"supply chain\w*|logistic\w*|supplier\w*|sourcing|inventory|inventories",
    "commodities": r"commodit\w*|crude|oil|gold|copper|steel|coal|grains?|gas|lithium|soybeans?|futures",
    "competition": r"compet\w*|rival\w*|market share|peers?|antitrust",
    "M&A": r"merger\w*|acquisi\w*|acquir\w*|takeover|divest\w*|buyout|M&A",
    "antitrust": r"antitrust|anti.competitive|competition authority|monopoly|CMA",
    "geopolitics": r"geopolit\w*|sanction\w*|war|conflict\w*|tensions?|retaliat\w*|national security",
    "technology adoption": r"adopt\w*|rollout|deploy\w*|implement\w*|artificial intelligence|AI",
    "launch": r"launch\w*|roll.out|introduc\w*",
    "market reaction": r"reaction\w*|respond\w*|rall\w*|sell.off|price (?:move\w*|action)|volatility|sentiment",
    "crypto": r"crypto\w*|bitcoin|blockchain|stablecoin\w*|Ethereum|tokeni[sz]\w*",
    "property": r"housing|mortgage\w*|reit\w*|rental|real estate|property",
    "comparative": r"compar\w*|versus|relative|peers?|diverg\w*|contrast\w*|compared|offset|difference|between",
    "causal": r"affect\w*|impact\w*|implications?|interact\w*|influenc\w*|explain\w*|why|effect\w*|shap\w*|driv\w*|signal\w*|led to|contribut\w*",
    "interaction": r"despite|amid\w*|against|simultaneous\w*|concurren\w*|coincid\w*|combined|interaction|interplay|interact\w*|reconcil\w*|alongside|even as|while|together",
}
PERIOD = re.compile(
    r"\b(?:[QH][1-4](?:\s*(?:FY)?20\d\d)?|(?:FY\s*)?20\d\d(?:[-/]\d+){0,2}|(?:next|past|previous|following|coming|first|second|third|fourth) (?:\w+ )?(?:quarter|year|month|week|meeting)|(?:near|short|medium|long)[ -]term|(?:Jan(?:uary)?|Feb(?:ruary)?|March|April|May|June|July|August|September|October|November|December)(?: \d{1,2},?)?(?: 20\d\d)?)\b",
    re.IGNORECASE,
)
METRICS = re.compile(
    r"\b(?:gross margin|profitability|revenues?|sales|EPS|earnings|profit\w*|EBITDA|valuation|price targets?|ratings?|economic growth|growth|debt|liquidity|volatility|spot price|margin\w*|market share|stakes?|shares?|holdings|ownership|demand|returns?|dividends?|cash flows?|CPI|inflation|GDP|interest rates?|yields?|price\w*|tariffs?|capex|capital expenditure|supply|production|costs?|orders?|capacity|capital allocation|funding|employment|confidence|adoption|exposure|timing|runway|risk\w*|P/E|dilution|guidance|valuation|probability)\b",
    re.IGNORECASE,
)


def distinct(values):
    return list(dict.fromkeys(values))


def describe(row, note, index):
    number, geo, industry, remaining = note.split(" ", 3)
    actors, parts = remaining.split("|")
    parts, actors = parts.split(";"), actors.split("/")
    if int(number) != index or not all(parts + actors):
        raise ValueError("Misaligned question annotations")
    q = row["question"]
    asks = coverage.clauses(q)
    topics = [
        k
        for k, pattern in TOPICS.items()
        if re.search(rf"\b(?:{pattern})\b", q, re.IGNORECASE)
    ]
    domains = policy.lenses(q)
    hypotheses = financial_drivers.hypotheses(q, domains)
    focus = [policy.LENSES[k] for k in domains]
    # Do not route using the notes. This is a separate description of the work implied by a question.
    dates = distinct(PERIOD.findall(q))
    targets = distinct(
        [f for a in asks if (f := consequences._focus(a, row["cutoff"]))]
    )
    future = (
        "explicit candidate"
        if targets
        else "implied scenario"
        if policy.UNCERTAINTY.search(q)
        else "monitor only"
    )
    sources = distinct([s.strip() for lens in focus for s in lens.sources.split(" / ")])
    if not sources:
        sources = [
            "dated original event disclosure",
            "independent industry or market series",
        ]
    measures = distinct(m.lower() for m in METRICS.findall(q + " " + " ".join(parts)))
    calculations = []
    if {"performance", "markets", "financing", "supply", "policy"} & set(domains):
        calculations.append("period change on aligned bases")
    if "ownership" in domains:
        calculations.append("share delta and denominator check")
    if "analysts" in domains or "valuation" in topics:
        calculations.append("like-for-like revision or multiple bridge")
    if "trade" in domains:
        calculations.append("exposed share times applicable rate")
    if "comparative" in topics:
        calculations.append("same-window spread or peer-relative change")
    if "transactions" in domains:
        calculations.append("cash and control bridge")
    complexity = (
        len(parts)
        + min(len(domains), 4)
        + int(len(actors) > 1)
        + int(future == "explicit candidate")
        + int("interaction" in topics)
    )
    risks = ["check dated publication before cutoff, including same-day ordering"]
    if {"ownership", "insiders"} & set(domains):
        risks.append("later filing or amendment about an earlier holding")
    if "policy" in domains:
        risks.append("revised vintage or later policy announcement")
    if {"clinical", "transactions", "regulation", "trade"} & set(domains):
        risks.append("later outcome substituted for pending decision")
    if "analysts" in domains:
        risks.append("undated consensus feed, paywall or retrospective target")
    if {"performance", "markets"} & set(domains):
        risks.append("restatement, a later close or back-adjusted series")
    checks = [x.check for x in focus] or [
        "Establish event timing and identify the affected party."
    ]
    opposition = [x.counter for x in focus] or [
        "Check common drivers against the proposed explanation."
    ]
    return {
        **row,
        "order": index,
        "geography": geo,
        "industry": industry,
        "actors": actors,
        "event": parts[0],
        "analytical_parts": parts,
        "objective": parts[-1],
        "explicit_text": asks or [q],
        "detected_parts": len(asks),
        "domains": domains or ["other"],
        "topic_signals": topics,
        "implicit_checks": checks,
        "historical": f"Establish {parts[0]} for {', '.join(actors)} by {row['cutoff']}. Check the comparator for {parts[1]}.",
        "forward_mode": future,
        "possible_forward_targets": targets or [parts[-1]],
        "metric_leads": measures,
        "calculation_leads": calculations or ["no obvious derived quantity"],
        "document_leads": sources,
        "period_mentions": dates,
        "forecast_window": "resolve stated period or next dated catalyst"
        if dates
        else "state a supported decision horizon",
        "hypotheses_to_challenge": hypotheses,
        "decision_test": (
            f"Trace {parts[0]} through {parts[1]} to {parts[-1]} for {actors[0]}."
            if len(parts) > 2
            else f"Test whether {parts[0]} changes {parts[-1]} for {actors[0]}."
        ),
        "causal_check": " → ".join(parts) + " (test, do not assume)",
        "comparison": "align named actors and comparators"
        if len(actors) > 1 or "comparative" in topics
        else "compare with prior conditions",
        "regulatory_check": [
            k
            for k in domains
            if k
            in {
                "clinical",
                "regulation",
                "trade",
                "transactions",
                "policy",
                "ownership",
                "insiders",
            }
        ],
        "ambiguity": checks[0],
        "conflicting_evidence": opposition,
        "retrieval_risk": risks,
        "leakage": risks[1:] or ["later event summaries or changing publisher pages"],
        "complexity": complexity,
        "resources": "extended"
        if complexity >= 8
        else "standard"
        if complexity >= 5
        else "focused",
    }


def inventory(path):
    notes = NOTES.read_bytes()
    if digest(notes) != PIN:
        raise ValueError("Changed annotation release")
    return [
        describe(row, note, i)
        for i, (row, note) in enumerate(
            zip(runner.tasks(path), notes.decode().splitlines(), strict=True), 1
        )
    ]


def summary(rows):
    hist = lambda vals: dict(Counter(vals).most_common())
    return {
        "questions": len(rows),
        "dataset_sha256": runner.PUBLIC["sha256"],
        "notes_sha256": PIN,
        **{
            k: hist(r[k] for r in rows)
            for k in (
                "industry",
                "geography",
                "forward_mode",
                "resources",
                "detected_parts",
            )
        },
        **{
            k: hist(key for r in rows for key in r[k])
            for k in ("domains", "topic_signals")
        },
        **{
            k + "_count": hist(len(r[k]) for r in rows)
            for k in ("analytical_parts", "actors", "domains", "document_leads")
        },
        "first_channel": hist(next(iter(r["hypotheses_to_challenge"])) for r in rows),
        "total_analytical_parts": sum(len(r["analytical_parts"]) for r in rows),
        "multiple_named_actors_or_groups": sum(len(r["actors"]) > 1 for r in rows),
        "dated_cutoffs": len({r["cutoff"] for r in rows}),
        "prospective_language": sum(
            bool(policy.UNCERTAINTY.search(r["question"])) for r in rows
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("questions", type=Path)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    rows = inventory(args.questions)
    args.directory.mkdir(exist_ok=True, parents=True)
    (args.directory / "questions.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    )
    (args.directory / "distribution.json").write_text(
        json.dumps(summary(rows), indent=2, ensure_ascii=False) + "\n"
    )


if __name__ == "__main__":
    main()
