"""Reconcile both published tables with the earlier system dossiers and cost chart. Offline."""

import csv
import re
import sys
from decimal import Decimal
from pathlib import Path

from ..evidence import ROOT, digest

SITE = "https://github.com/financegym/financegym.github.io/blob/5e9781aade17508ca60533f5926d5486b2447e01"
REPOS = {
    "FinanceHarness": "google-research/google-research/tree/b53e741d3a3c95db4c4346e893f1094a3d7ad599/finance_harness",
    "ReAct": "ysymyth/ReAct/tree/6bdb3a1fd38b8188fc7ba4102969fe483df8fdc9",
    "ReMo": "quanwei0/ReMo/tree/42113120b8b6bc0a6205a6bb7fa4b8e8737bdbb9/benchmarks/financegym",
    "GPT-Researcher": "assafelovic/gpt-researcher/tree/8b474fe7d92aca112601cb87e1ec0999103bc01a",
    "STORM": "stanford-oval/storm/tree/fb951af7744dab086e34962e9bc6fe878e145f83",
    "OpenClaw": "openclaw/openclaw/tree/b62eec8f65876f8566e0ab192c58b12db650cc69",
    "deepagents": "langchain-ai/deepagents/tree/43ed338e3fc5d5fcb7880cb9b2acce4b7b2e68a5",
    "Tongyi-DR": "Alibaba-NLP/DeepResearch/tree/f72f75d8c3eb842f2bbbab096a12206ff66e270f",
    "OpenResearcher": "TIGER-AI-Lab/OpenResearcher/tree/785fd6ba5fcbc068daa4a2f07bbe0964f2983c86",
    "MiroThinker": "MiroMindAI/MiroThinker/tree/1c4253f6774bf40314271a827304b842100e054c",
}
UNKNOWN = "undisclosed"


def snapshot(script, site):
    if (
        digest(script)
        != "c9d2613739c25f6668acd3d41b501d2e8c116cfe2744114280e0a19b255abbda"
    ):
        raise ValueError("Unexpected leaderboard release")
    text = script.decode()
    refs = {
        k: (name, url)
        for k, name, url in re.findall(
            r'(\w+):\s*\{ name: "([^"]+)",\s*url: "([^"]+)"', text
        )
    }
    chart = re.findall(
        r'data-label="([^"]+)"[^>]+data-score="([\d.]+)" data-cost="([\d.]+)"',
        site.decode(),
    )
    with (ROOT / "research/leaderboard-entries.csv").open() as prior:
        older = {(r["tab"], r["system"]): r for r in csv.DictReader(prior)}
    result = []
    for tab, marker in [
        ("Current", "FG_LEADERBOARD_CURRENT"),
        ("Previous", "FG_LEADERBOARD"),
    ]:
        section = text.split("window." + marker + " = [", 1)[1].split("];", 1)[0]
        for rank, row in enumerate(re.findall(r"\{([^{}]+)\}", section), 1):
            fields = {
                k: a or b
                for k, a, b in re.findall(r'(\w+):\s*(?:"([^"]+)"|([\w.]+))', row)
            }
            system = fields["system"]
            family, reference = refs[fields["ref"].split(".")[-1]]
            model = system.partition(" · ")[0]
            author = fields.get("contrib", "")
            scores = {
                "overall": fields["overall"],
                "pre": fields["hindsight"],
                "post": fields["foresight"],
                "se": fields["se"],
            }
            prior = older.pop((tab, system), None)
            if prior:
                if any(
                    str(prior[k]) != v
                    for k, v in {
                        **scores,
                        "family": family,
                        "contributor": author,
                    }.items()
                ):
                    raise ValueError("Changed historical row " + system)
                finding = prior["finding"]
                cost = prior["estimated_usd_per_query"]
            elif family == "Antigravity":
                finding = "Highest Current post score outside FinanceHarness. No same-backbone control or public run trace."
                cost = ""
            else:
                raise ValueError("Unknown configuration")
            if cost:
                candidates = [x for x in chart if x[1:] == (scores["overall"], cost)]
                if len(candidates) != 1 or tab != "Previous":
                    raise ValueError("Unmatched cost " + system)
                chart.remove(candidates[0])
            repo = "https://github.com/" + REPOS[family] if family in REPOS else UNKNOWN
            docs = repo if repo != UNKNOWN else reference
            if family == "Antigravity":
                docs = "https://antigravity.google/docs/learn/how-agents-work/"
            result.append(
                dict(
                    tab=tab,
                    rank=rank,
                    system=system,
                    model=model,
                    framework=family,
                    attribution=author
                    or "FinanceGym in-house, individual runner undisclosed",
                    org="University of Minnesota & Morgan Stanley (affiliation)"
                    if author
                    else "FinanceGym authors",
                    **scores,
                    judge=(
                        "Gemini-2.5-Flash + Gemini-4-neon + Claude Opus 5.5"
                        if tab == "Current"
                        else "original single judge (site)"
                    ),
                    evaluated=UNKNOWN,
                    observed="2026-12-12",
                    questions=400,
                    cost_chart_usd_per_query=cost or UNKNOWN,
                    estimated_400_usd=str(Decimal(cost) * 400) if cost else UNKNOWN,
                    actual_paid_usd=UNKNOWN,
                    runtime=UNKNOWN,
                    repo=repo,
                    paper=reference if "arxiv.org" in reference else UNKNOWN,
                    documentation=docs,
                    public_scored_report="none identified for this exact run",
                    reproducibility="framework source only"
                    if repo != UNKNOWN
                    else "published description only",
                    limitation="No official private corpus, full grading key or complete execution manifest.",
                    observation=finding,
                    board=SITE + "/assets/leaderboard.js",
                )
            )
    if older or chart or len(result) != 50 or len(refs) != 12:
        raise ValueError("Incomplete inventory")
    return result


if __name__ == "__main__":
    rows = snapshot(Path(sys.argv[1]).read_bytes(), Path(sys.argv[2]).read_bytes())
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
