"""Hand-authored contract responses for the already-public Disney development case."""

import json

from scripts.disney_hulu_case import filing_blocks

from ..evidence import ROOT, Passage, digest
from ..workflow import Task, release, research

ANCHORS = ("what did Disney expect to pay", "what could change the final amount")
NEEDS = (
    "What initial payment did Disney expect and on what conditions?",
    "What could change the final amount of the transaction?",
)


def case():
    root = ROOT.parents[1] / "cases/disney-hulu-2023-11-02/agent"
    info = json.loads((root / "manifest.json").read_bytes())
    source = info["source"]
    raw = (root / source["file"]).read_bytes()
    if digest(raw) != source["sha256"]:
        raise ValueError("Changed Disney filing")
    contents = filing_blocks(raw, source)
    evidence = [
        Passage(
            "Disney Form 8-K",
            source["source_url"],
            source["source_url"],
            "Disney",
            source["filing_date"],
            "sec_filing",
            source["section"],
            b,
        )
        for b in contents
        if len(b) >= 20
    ]
    return Task(info["question"], info["cutoff"]), evidence


def response(stage, prompt, limit):
    payload = json.loads(prompt["input"])

    def claim(mode, text, *quotes):
        refs = []
        for q in quotes:
            pid = next(k for k, p in payload["passages"].items() if q in p["text"])
            text = text.replace("SOURCE" + str(len(refs)), pid)
            refs.append({"passage": pid, "quote": q})
        return {"mode": mode, "text": text, "citations": refs}

    if stage == "orchestrator.plan":
        result = {
            "requires_calculation": False,
            "needs": [
                {
                    "anchor": a,
                    "question": n,
                    "search": {
                        "query": n + " Disney Hulu appraisal",
                        "titles": ["Hulu"],
                        "filing_terms": "Disney Hulu",
                    },
                }
                for a, n in zip(ANCHORS, NEEDS)
            ],
        }
    elif stage == "research.evidence":
        result = {"searches": [], "open_pages": []}
    elif stage in {"lead.memo", "forecast.analyze", "lead.revise"}:
        floor = "a guaranteed floor value of $27.5 billion"
        payment = "approximately $8.61 billion"
        due = "On or before December 1, 2023"
        condition = "if the full amount of such outstanding capital call contributions remains unpaid on such date."
        upside = "greater than the guaranteed floor value, Disney will pay NBCU"
        appraisal = (
            "determined in accordance with the parties’ agreed appraisal process"
        )
        outlook = {
            "base_case": claim(
                "conditional",
                "If unpaid contributions stay outstanding, the initial cash requirement should follow the filing estimate.",
                condition,
            ),
            "mechanism": claim(
                "interpretation",
                "The outstanding capital calls reduce the cash due at the first payment.",
                condition,
            ),
            "horizon": claim(
                "interpretation",
                "The appraisal can settle the price after the initial payment date.",
                appraisal,
            ),
            "alternative": claim(
                "conditional",
                "A higher valuation could increase the consideration attributable to NBCUniversal’s stake.",
                upside,
            ),
            "reversal": claim(
                "conditional",
                "I would revise the cash estimate upward if the appraisers establish equity value above the floor.",
                upside,
            ),
        }
        if stage == "forecast.analyze":
            result = {
                "hypotheses": [
                    {
                        "need": "R2",
                        "call": outlook["base_case"],
                        "countercase": outlook["alternative"],
                    }
                ]
            }
            if prompt["text"]["format"]["name"] == "FocusedOutlookNotes":
                result["hypotheses"][0]["balance"] = {
                    "primary": outlook["base_case"]["citations"][0]["passage"],
                    "contrary": outlook["alternative"]["citations"][0]["passage"],
                    "primary_signal": "guidance",
                    "contrary_signal": "assumption",
                    "confidence": "low",
                    "constraint": "measurement",
                }
        else:
            result = {
                "answers": [
                    {
                        "need": "R1",
                        "claims": [
                            claim(
                                "fact",
                                "Disney expected an initial payment of about {{SOURCE0|$8.61 billion}} on or before {{SOURCE1|December 1, 2023}}, assuming the capital contributions remained unpaid.",
                                payment,
                                due,
                                condition,
                            )
                        ],
                    },
                    {
                        "need": "R2",
                        "claims": [
                            claim(
                                "fact",
                                "The {{SOURCE0|$27.5 billion}} floor applied to all of Hulu’s equity.",
                                floor,
                            ),
                            claim(
                                "interpretation",
                                "The final price was still unknown. An appraisal above the floor would trigger an additional payment for NBCUniversal’s share.",
                                upside,
                                appraisal,
                            ),
                        ],
                    },
                ],
                "outlook": outlook,
            }
    elif stage.startswith("review."):
        # Deliberately a contract fixture. Model reasoning and blind grading are separate tests.
        result = {
            "checks": [
                {
                    "item": k,
                    "grade": "direct",
                    "witness": items[0],
                    "reason": "Expected reference text in the Disney contract fixture.",
                }
                for k, items in payload["item_text"].items()
            ],
            "missed_question_parts": [],
            "unsupported_claims": [],
        }
    else:
        raise AssertionError(f"Unexpected fixture stage: {stage}")
    return json.dumps(result, ensure_ascii=False)


def demonstrate():
    task, library = case()
    calls = []

    def ask(stage, prompt, limit):
        calls.append(stage)
        return response(stage, prompt, limit)

    answer = research(task, lambda jobs, cutoff: library, ask)
    report = release(answer)
    return {
        "kind": "hand-authored responses, real dated filing",
        "provider_calls": 0,
        "stages": calls,
        "memo_sha256": digest(report.encode()),
        "memo": report,
    }
