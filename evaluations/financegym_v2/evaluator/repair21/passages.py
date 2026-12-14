"""Pair fixed-scorer results with individual reference and numeric coverage. Evaluator only."""

import argparse
import gzip
import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

from scripts.sol_baseline import json_bytes

from ...__main__ import offline
from ...evidence import digest
from ...preparation_spend import BASE
from ...quality_account import require
from ..filing_study import QUESTIONS, checked, corpus, witness_hit

# Descriptions of the *original* misses. Diagnostic metadata never reaches selection.
LABELS = {
    "00206": "Industry and firm overview needed to establish metric applicability",
    "00215": "Capital intensity needs the asset base and operating revenue discussion",
    "00288": "Quarterly change table was fragmented",
    "00299": "Managed segment net revenue table was incomplete",
    "00394": "Segment table lost to consolidated earnings",
    "00464": "Cyclical industry risk outside selected text",
    "00499": "Capital intensity crosses three statements",
    "00517": "Revenue mix in a segment note",
    "00521": "Acquisitions need an investing cash flow cross-check",
    "00540": "Turnover needs cost of sales as well as inventory",
    "00566": "Maturities and borrowing schedule outside the balance sheet",
    "00669": "Cost and pretax earnings explanation outside the margin excerpt",
    "00702": "Exceptional income needs the full comparison periods",
    "00735": "Statutory legal proceedings section displaced",
    "00757": "Customer concentration in narrative disclosure",
    "00790": "Fixed investment spans multiple statements",
    "00839": "Executive background in an adjacent release paragraph",
    "01009": "Operating regions continue onto the next page",
    "01028": "Geographic totals separated from their heading",
    "01079": "Acquisition terms in notes",
    "01091": "Individual actions in litigation footnote",
    "01107": "Litigation settlement continues across consecutive pages",
    "01148": "Industry overview cut short",
    "01198": "Revenue bridge commentary beyond selected rows",
    "01290": "Revenue dependence spread across multiple risk factors",
    "01328": "Restructuring schedule separated from income statement",
    "01484": "Regional growth table outside consolidated results",
    "01858": "Dividend history in commentary",
    "01865": "Organic and acquired changes split across a segment bridge",
    "01902": "Category commentary omitted by headline sales ranking",
    "01911": "Reconciliation versus interest table",
    "01930": "Reported versus underlying sales bridge",
    "01981": "Retention discussion outside selected span",
    "02024": "Benefit accrual context distinct from payment schedule",
    "02416": "Acquisitions footnote crosses a page boundary",
    "02419": "Separation costs in management discussion",
    "02608": "Margin operands available despite formatting mismatch",
    "02981": "Income statement layout and token order",
    "03069": "Expense ratio needs both income and cash-flow statements",
    "03838": "Revenue table layout and token order",
    "03849": "Capital investment table layout and token order",
    "04417": "Inventory balance table layout and token order",
    "04481": "EBITDA needs a cash-flow add-back",
    "04660": "Working capital table layout and token order",
    "04735": "Operating cash flow and liabilities excerpts incomplete",
    "05915": "Asset turnover table layout and token order",
    "07661": "Cash-flow layout and token order",
    "10130": "Turnover inputs span two differently extracted tables",
    "10420": "Statement of operations comparison truncated",
}


def figures(text):
    # Diagnostic only. Count absolute digit strings in the correct page, excluding
    # common year labels and small footnote integers. No assertion of units or sign.
    return {
        x.replace(",", "")
        for x in re.findall(r"(?<!\d)\d[\d,]*\.?\d*", text)
        if not re.fullmatch(r"(?:19|20)\d\d[.,]?", x)
        and (len(re.sub(r"\D", "", x)) > 2 or "." in x)
    }


def audit(folder, original, candidate, comparison):
    base = json.loads((BASE / "filing-comparison.json").read_bytes())
    new = json.loads(comparison.read_bytes())
    raw = checked(folder / "inputs.json", base["inputs_sha256"])
    docs = json.loads(raw)["texts"]
    arms = [json.loads(f.read_bytes()) for f in (original, candidate)]
    require(
        [x["registration"] for x in arms] == [base["candidate"], new["candidate"]]
        and all(x["inputs_sha256"] == digest(raw) for x in arms),
        "Different filing comparison inputs",
    )
    selections = [{row["case"]: row for row in data["selection"]} for data in arms]
    keys = {
        r["financebench_id"]: r
        for r in map(
            json.loads,
            checked(
                corpus.CACHE / "financebench_open_source.jsonl", QUESTIONS
            ).splitlines(),
        )
    }

    @lru_cache(maxsize=4)
    def pages(doc):
        h = docs[doc]["text_sha256"]
        return json.loads(gzip.decompress(checked(folder / (h + ".json.gz"), h)))

    report = {}
    totals = [Counter(), Counter()]
    for before, after in zip(base["rows"], new["rows"], strict=True):
        cid = before["case"]
        require(cid == after["case"], "Changed question order")
        item = keys[cid]
        refs = []
        for ref in item["evidence"]:
            num = ref["evidence_page_num"] + 1
            label = ref["evidence_text"]
            numbers = figures(label)
            found = []
            for i, arm in enumerate(selections):
                snippets = arm[cid]["texts"].get(str(num), [])
                hit = witness_hit(label, snippets)
                nums = set().union(*(figures(text) for text in snippets))
                totals[i].update(
                    excerpts=1,
                    matched=int(hit),
                    numbers=len(numbers),
                    numbers_present=len(numbers & nums),
                    numeric_excerpts=bool(numbers),
                    all_numbers=bool(numbers) and numbers <= nums,
                )
                found.append(
                    {
                        "page_read": bool(snippets),
                        "matched": hit,
                        "numeric_hits": len(numbers & nums),
                    }
                )
            refs.append(
                {
                    "page": num,
                    "numeric_count": len(numbers),
                    "before": found[0],
                    "after": found[1],
                    "both_renderings_match": witness_hit(
                        label, pages(ref["doc_name"])[num - 1]
                    ),
                }
            )
        for i, rec in enumerate((before, after)):
            met = all(ref[("before", "after")[i]]["matched"] for ref in refs)
            require(
                met == bool(rec["revised"]["all_text_witnesses"]),
                "Changed passage grade",
            )
        if (
            not before["revised"]["all_text_witnesses"]
            or not after["revised"]["all_text_witnesses"]
        ):
            missing = [k for k in refs if not k["after"]["matched"]]
            report[cid] = {
                "question": item["question"],
                "diagnosis": LABELS.get(cid[-5:], "new regression"),
                "earliest": "page selection"
                if not before["revised"]["all"]
                else (
                    "extraction mismatch"
                    if not before["revised"]["full_page_text_ceiling"]
                    else "excerpt truncation"
                ),
                "references": refs,
                "remaining": "none"
                if not missing
                else (
                    "text extraction or reference disagreement"
                    if all(not x["both_renderings_match"] for x in missing)
                    else "source selection or span"
                ),
            }
    return {
        "candidate": new["candidate"],
        "before": base["overall"]["revised"],
        "after": new["overall"]["revised"],
        "by_excerpt": totals,
        "incomplete_at_entry_or_exit": report,
        "scope": "Repeated public development cases with supplied filings. Absolute number coverage is a proxy only. No model calculation or grading.",
    }


if __name__ == "__main__":
    offline()
    parser = argparse.ArgumentParser()
    for parameter in ("folder", "original", "candidate", "comparison"):
        parser.add_argument(parameter, type=Path)
    print(json_bytes(audit(**vars(parser.parse_args()))).decode(), end="")
