import argparse
import re
from collections import defaultdict
from decimal import Decimal as D
from pathlib import Path

from scripts.run_checkpoint import load
from scripts.sol_baseline import json_bytes

from .. import preparation_spend, workflow
from ..__main__ import offline
from ..evidence import day, digest
from ..quality_account import require

BASE = preparation_spend.BASE


def outcome(folder, row):
    if row["state"] == "blocked":
        require(
            row.get("unresolved")
            and not (folder / "result.json").exists()
            and digest(json_bytes(load(folder / "run.json"))) == row["run_hash"],
            "Unconfirmed attempt drift",
        )
        return None
    d = load(folder / "result.json")
    require(
        digest(json_bytes(d)) == row["result_hash"] and row["state"] == d["state"],
        "Changed operator file",
    )
    return d


def excerpts(ledger, private):
    """Export short analyst quotations and source locations without the calls, keys or unpublished drafts."""
    out = {}
    for key, row in ledger["rows"].items():
        rev, arm, case, _ = key.split("/")
        t = row["ticket"]
        d = outcome(private / key, row)
        checks = load(BASE / (rev + "-review.json"))["grades"][case + "/" + arm]
        if d is None or d["state"] not in {"complete", "qualified"}:
            require(not checks["lines"], "Unreleased text")
            continue
        memo = workflow.release(d)
        lines = memo.splitlines()
        sources = {}
        quotes = {}
        for number in checks["lines"]:
            if not number:
                continue
            raw = lines[number - 1]
            ids = re.findall(r"\[(P\d+)[,\]]", raw)
            text = raw.split(" [P")[0]
            require(text and ids and number > 0, "Missing review excerpt")
            quotes[str(number)] = {"text": text, "pids": ids}
            for pid in ids:
                src = d["evidence"][pid]
                require(day(src["available"]) <= day(t["cutoff"]), "Late evidence")
                sources[pid] = {
                    k: src[k] for k in ("available", "locator", "url", "kind")
                }
        out[key] = {
            "memo_sha256": d["memo_sha256"],
            "characters": len(memo),
            "cited_editions": len(
                {
                    d["evidence"][k]["edition"]
                    for k in re.findall(r"\[(P\d+)[,\]]", memo)
                }
            ),
            "evidence_editions": len({v["edition"] for v in d["evidence"].values()}),
            "forecast": d.get("forecast_handoff"),
            "quotes": quotes,
            "sources": sources,
        }
    return out


def transitions(ledger, private):
    """Measure what changed without releasing a rejected draft or private review text."""
    data = {}
    for key, row in ledger["rows"].items():
        d = outcome(private / key, row)
        if d is None:
            data[key] = {
                "status": "blocked",
                "steps": [],
                "writer_editions": 0,
                "cited_editions": 0,
                "published_kinds": [],
                "needs": None,
                "proposals": None,
                "retained_direct": None,
                "dropped_direct": None,
            }
            continue
        terminal = row["state"] in {"complete", "qualified"}
        steps = []
        for h in d.get("history", []):
            steps.append(
                {
                    "direct": [
                        check["item"]
                        for check in h["review"]["checks"]
                        if check["grade"] == "direct"
                        and check["item"] not in h["failures"]
                    ],
                    "open": sorted(h["failures"]),
                    "missed_clauses": len(h["review"].get("missed_question_parts", [])),
                    "rendered_sha256": h["reviewed_sha256"],
                }
            )
        if terminal:
            require(
                steps and steps[-1]["rendered_sha256"] == d["memo_sha256"],
                "Unreviewed text",
            )
        context = d.get("evidence", {})
        pids = (
            set(re.findall(r"\[(P\d+)[,\]]", d.get("memo", ""))) if terminal else set()
        )
        require(pids <= set(context), "Missing citation")
        data[key] = {
            "status": row["state"],
            "steps": steps,
            "needs": len(d.get("needs", {})),
            "writer_editions": len({p["edition"] for p in context.values()}),
            "cited_editions": len({context[k]["edition"] for k in pids}),
            "published_kinds": sorted({context[k]["kind"] for k in pids}),
            "retained_direct": sorted(
                set(steps[0]["direct"]) & set(steps[-1]["direct"])
            )
            if len(steps) > 1
            else None,
            "dropped_direct": sorted(set(steps[0]["direct"]) - set(steps[-1]["direct"]))
            if len(steps) > 1
            else None,
            "proposals": d.get("forecast_handoff"),
        }
    return data


def evaluate(ledger, cited, outcomes, base=BASE):
    rows = {}
    by_arm = defaultdict(list)
    released = set()
    for rev in ledger["registrations"]:
        raw = (base / (rev + "-review.json")).read_bytes()
        data = load(base / (rev + "-review.json"))
        require(
            data["version"] == rev and digest(raw) == outcomes[rev]["review_sha256"],
            "Ex ante assessment drift",
        )
        for slot, grade in data["grades"].items():
            case, arm = slot.split("/")
            k = f"{rev}/{arm}/{case}/{arm}"
            r = ledger["rows"][k]
            t = r["ticket"]
            state = r["state"]
            ok = state in {"complete", "qualified"}
            marks = grade["marks"]
            require(
                len(marks) == 7 and all(type(n) is int and 0 <= n <= 4 for n in marks),
                "Invalid criterion",
            )
            actual = outcomes[rev]["events"][case]
            require(
                day(t["cutoff"]) < day(actual["available"])
                and actual["url"].startswith("https://"),
                "Outcomes must be resolved separately",
            )
            require(
                grade["call"] in (*actual["options"], "absent")
                and actual["direction"] in actual["options"],
                "Unrecognised event outcome",
            )
            require(
                k not in rows and type(grade["material"]) is bool, "Invalid assessment"
            )
            if ok:
                require(
                    len(grade["lines"]) == 7
                    and all(type(n) is int and n >= 0 for n in grade["lines"]),
                    "Invalid evidence index",
                )
                released.add(k)
                obs = cited[k]
                for mark, n in zip(marks, grade["lines"], strict=True):
                    if not mark:
                        continue
                    quote = obs["quotes"][str(n)]
                    require(
                        n > 0
                        and quote["text"]
                        and quote["pids"]
                        and all(
                            day(obs["sources"][pid]["available"]) <= day(t["cutoff"])
                            for pid in quote["pids"]
                        ),
                        "Missing or late evidence",
                    )
            else:
                require(
                    not any(marks) and grade["call"] == "absent" and not grade["lines"],
                    "Credit for a withheld report",
                )
            h, f = sum(marks[:4]), sum(marks[4:])
            rows[k] = {
                "historical": h,
                "reasoning": f,
                "correct_direction": int(ok and grade["call"] == actual["direction"]),
                "useful": ok and h >= 12 and f >= 9 and not grade["material"],
                "state": state,
                "released": ok,
                "cost": r["cost"],
                "peak": r["peak_required_usd"],
                "held": r.get("unresolved", {}).get("reservation_usd", "0"),
                "revised": any(c["stage"] == "lead.revise" for c in r["calls"]),
                "elapsed_ms": r["elapsed_ms"],
            }
            by_arm[rev + "/" + arm].append(rows[k])
    require(
        set(rows) == set(ledger["rows"]) and released == set(cited),
        "Missing or extra scored attempt",
    )

    def totals(items):
        cost = sum(D(i["cost"]) for i in items)
        n = sum(i["useful"] for i in items)
        return {
            "n": len(items),
            **{
                k: sum(i[k] for i in items)
                for k in (
                    "released",
                    "useful",
                    "historical",
                    "reasoning",
                    "correct_direction",
                    "revised",
                )
            },
            "spent": str(cost),
            "held": str(sum(D(i["held"]) for i in items)),
            "cost_per_useful": str(round(cost / n, 8)) if n else None,
        }

    return {
        "scope": "Unblinded development, every planned attempt, with 16 historical, 12 reasoning and one direction point per report. No conversion to benchmark scores.",
        "attempts": rows,
        "groups": {k: totals(v) for k, v in by_arm.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--originals", type=Path)
    args = parser.parse_args()
    offline()
    preparation_spend.report()
    ledger = load(BASE / "quality-receipts.json")
    cited = load(BASE / "quality-excerpts.json")
    if args.originals:
        require(
            transitions(ledger, args.originals) == load(BASE / "transitions.json"),
            "Different review history",
        )
        require(
            excerpts(ledger, args.originals) == cited,
            "Excerpts differ from original reports",
        )
    print(
        json_bytes(evaluate(ledger, cited, load(BASE / "resolutions.json"))).decode(),
        end="",
    )


if __name__ == "__main__":
    main()
