"""Compare recorded decisions on unchanged drafts. Requires private, guarded local replay."""

import json
import sys
from collections import Counter
from pathlib import Path

from scripts.sol_baseline import json_bytes

from ... import assurance
from ... import workflow as w
from ...evidence import Passage

P = Path(__file__).resolve().parents[2] / "research/preparation"


def read(path):
    return json.loads(path.read_bytes())


def needset(x):
    return {name: w.Need.model_validate(n) for name, n in x["needs"].items()}


def frozen(path):
    ledger = read(P / "quality-receipts.json")
    trace = {
        k: v
        for name in ledger["registrations"]
        for k, v in read(path / (name + ".json")).items()
    }
    if sorted(trace) != sorted(ledger["rows"]) or len(trace) != 30:
        raise ValueError("Lost an assignment")
    return ledger["rows"], trace


def draft(record, step):
    raw = record["outputs"]
    d = w.Draft.model_validate(raw["lead.memo"])
    if not step:
        return d
    patch = w.RepairDraft.model_validate(raw["lead.revise"])
    failures = record["inputs"]["lead.revise"]["repair"]
    answers = {a.need: a for a in d.answers}
    answers.update({a.need: a for a in patch.answers if a.need in failures})
    if patch.outlook:
        fields = {
            k: getattr(patch.outlook, k)
            for k in w.FIELDS
            if (k in failures or not d.outlook or "outlook" in failures)
            and getattr(patch.outlook, k)
        }
        if d.outlook:
            d.outlook = d.outlook.model_copy(update=fields)
        elif len(fields) == len(w.FIELDS):
            d.outlook = w.Outlook(**fields)
    d.answers = list(answers.values())
    return d


def step_review(record, step, task):
    stage = "review.recheck" if step else "review.initial"
    x = record["inputs"][stage]
    obj = record["outputs"][stage]
    review = w.decode(json.dumps(obj), w.Review, x)
    needs = needset(x)
    ev = {i: Passage(**p) for i, p in x["passages"].items()}
    if any(not w.research_policy.admissible(p, task.cutoff) for p in ev.values()):
        raise ValueError("Ineligible input")
    saved = record["reviews"][step] if step < len(record["reviews"]) else None
    memo, blocks, issues = w.assemble(
        task, needs, draft(record, step), ev, x["calculations"]
    )
    # A change in rendered text invalidates the old grade, even if beneficial.
    same = memo == x["exact_memo"]
    if saved is not None:
        if saved["memo"] != x["exact_memo"]:
            raise ValueError("Unrecognized original")
        original = saved["defects"]
        now = w.assess(
            saved["memo"],
            saved["blocks"],
            saved["issues"],
            needs,
            review,
            x["calculations"],
        )
        rows = saved["blocks"]
    else:
        if not same:
            return {
                "format": "decoded without regrading",
                "matching_render": False,
                "compiler_issues": issues,
            }, {}
        rows = blocks
        now = w.assess(memo, blocks, issues, needs, review, x["calculations"])
        original = {"schema": ["Historical format failure"]}
    claims = assurance.chart(
        rows, review, now, x["calculations"], x["passages"], x["forward_obligations"]
    )
    results = []
    for v in review.checks:
        grounded = w.witnessed(
            v.witness, rows.get(v.item, []), x["exact_memo"].splitlines()
        )
        results.append(
            {
                "item": v.item,
                "grade": v.grade,
                "witness": grounded,
                "present": bool(rows.get(v.item)),
                "blocked": v.item in now,
                "classification": "empty"
                if not rows.get(v.item)
                else "unbound"
                if not grounded
                else "bound",
                "claims": [i for i, row in claims.items() if row["item"] == v.item],
            }
        )
    changes = {
        k: {
            "old": len((saved or {}).get("blocks", {}).get(k, ())),
            "new": len(blocks.get(k, ())),
        }
        for k in [*needs, *w.FIELDS]
        if len((saved or {}).get("blocks", {}).get(k, ())) != len(blocks.get(k, ()))
    }
    return {
        "before": sorted(original),
        "after": sorted(now),
        "matching_render": same,
        "old_compiler": x["compiler_issues"],
        "compiler_issues": issues,
        "counts_changed": changes,
        "judgments": results,
        "disputes": [
            {
                "item": u.item,
                "local": any(u.witness in c["text"] for c in rows.get(u.item, [])),
            }
            for u in review.unsupported_claims
        ],
        "clauses_missed": len(review.missed_question_parts),
        "text_sha256": w.digest(x["exact_memo"].encode()),
    }, claims


def ideas(k, record, task):
    if not (raw := record["outputs"].get("forecast.analyze")):
        return []
    x = record["inputs"]["forecast.analyze"]
    ps = {
        pid: {**p, "proof": {"locator": p["locator"]}}
        for pid, p in x["passages"].items()
    }
    notes = w.OutlookNotes.model_validate(raw)
    _, _, decisions = w.forecast_decisions(
        notes, x["needs"], task, ps, x["calculations"]
    )
    original = record["inputs"]["lead.memo"].get("forecast_notes_to_verify", [])
    for h, row in zip(notes.hypotheses, decisions, strict=True):
        row["original_pair"] = any(
            h.call.model_dump() == p["call"]
            and h.countercase.model_dump() == p["countercase"]
            for p in original
        )
        row["duplicate_in_slot"] = sum(h == other for other in notes.hypotheses) > 1
    return decisions


def replay(root):
    ledger, trace = frozen(root)
    original = read(P / "development.json")["attempts"]
    transitions = read(P / "transitions.json")
    results = {}
    for index, k in enumerate(sorted(trace)):
        b = trace[k]
        ticket = ledger[k]["ticket"]
        task = w.Task(ticket["question"], ticket["cutoff"])
        calls = ledger[k]["calls"]
        ctx = b["inputs"]
        stages = {
            name: {
                "documents": len(
                    {p["edition"] for p in x.get("passages", {}).values()}
                ),
                "passages": len(x.get("passages", {})),
                "context_sha256": assurance.key(x),
                "calculations": len(x.get("calculations", {})),
            }
            for name, x in ctx.items()
        }
        row = results[k] = dict(
            attempt=index + 1,
            **original[k],
            question=ticket["question"],
            cutoff=ticket["cutoff"],
            arm=ticket["arm"],
            calls=[
                {
                    s: c[s]
                    for s in (
                        "stage",
                        "model",
                        "estimated_model_cost_usd",
                        "reservation_usd",
                    )
                }
                for c in calls
            ],
            queries=sum(len(a["terms"]) for a in b["queries"]),
            editions=len({s[0] for a in b["queries"] for s in a["sources"]}),
            receipt_sha256=assurance.key(b),
            stages=stages,
            proposals=ideas(k, b, task),
            steps=[],
            lost_grades=transitions[k].get("dropped_direct") or [],
        )
        previous = {}
        for step in range(int("review.initial" in ctx) + int("review.recheck" in ctx)):
            stats, claims = step_review(b, step, task)
            if step and claims:
                before = ctx["lead.revise"]["repair"]
                act = assurance.changes(previous, claims, before, [])
                stats["transitions"] = dict(
                    **act, removed_items=[previous[i]["item"] for i in act["removed"]]
                )
                stats["lost_identity_preserved"] = {
                    item: all(
                        i in claims for i, v in previous.items() if v["item"] == item
                    )
                    for item in row["lost_grades"]
                }
            previous = claims
            row["steps"].append(stats)
        if "review.recheck.format" in b["outputs"]:
            w.decode(
                json.dumps(b["outputs"]["review.recheck.format"]),
                w.Review,
                ctx["review.recheck"],
            )
            row["redundant_formula_checked_twice"] = True
    steps = [step for row in results.values() for step in row["steps"]]
    checks = [v for s in steps for v in s.get("judgments", [])]
    ideas_all = [a for r in results.values() for a in r["proposals"]]
    direct = [v for v in checks if v["grade"] == "direct"]
    if len(ideas_all) != 44 or sum(h["original_pair"] for h in ideas_all) != 24:
        raise ValueError("Proposal population drift")
    if any(not v["blocked"] and not v["witness"] for v in direct):
        raise ValueError("Positive without local support")
    return {
        "attempts": results,
        "metrics": {
            "steps": len(steps),
            "judgments": len(checks),
            "direct": len(direct),
            "original_pairs": sum(h["original_pair"] for h in ideas_all),
            "decisions": Counter(d["decision"] for d in ideas_all),
            "binding": Counter(v["classification"] for v in direct),
            "same": sum(s["matching_render"] for s in steps),
            "disputes": sum(len(s.get("disputes", [])) for s in steps),
            "calls": sum(len(t["calls"]) for t in results.values()),
        },
    }


if __name__ == "__main__":
    if not getattr(sys, "thesistape_offline", False):
        raise ValueError("Offline guard required")
    print(json_bytes(replay(Path(sys.argv[1]))).decode(), end="")
