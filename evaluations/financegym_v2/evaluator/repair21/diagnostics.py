"""Retrospective, unblinded challenge checks. No earned credit is transferable to FinanceGym."""

import json
import sys
from collections import Counter
from pathlib import Path

from scripts.sol_baseline import json_bytes

from ... import history
from ... import workflow as w
from ...evidence import day, digest
from ...quality_account import require
from .audit import P, frozen, read

# Position in the fixed opening receipt order. Each zero is an absence after
# reading the entire release. Each excerpt points to the nearest relevant claim.
# The second test demands something more specific than a direction or watch item.
TESTS = {
    "banks": (
        "Inflation trend with a comparable print",
        "Explain what credit deterioration would substitute for tightening",
    ),
    "accelerators": (
        "Contribution to the sales change, not sales mix",
        "Delivery constraint and margin implications relative to guidance",
    ),
    "equipment": (
        "Sales and bookings on comparable current and earlier bases",
        "Explain the recognition hurdle and how much headroom remains",
    ),
    "payments": (
        "Quantified value capture separate from exchange mechanics",
        "A timing indicator that can disconfirm the closing call early",
    ),
    "retail": (
        "The actual reported traffic and ticket changes",
        "Isolate a leading driver of the sales comparison",
    ),
    "prices": (
        "Annual aggregate energy alongside shelter",
        "Explain what would outweigh the easing signal and why",
    ),
    "devices": (
        "Both segment changes and group reconciliation",
        "Quantified hurdle against the prior comparable quarter",
    ),
    "sterling": (
        "Identify the relevant wage series and scope",
        "Link the wage trend to service prices and the vote",
    ),
    "employment": (
        "Survey basis, sector concentration and revisions",
        "Specify a contrary labour signal, distinct from the result",
    ),
}
# Line numbers count blanks in the exact visible memo, starting at 1.
NOTES = {
    2: (
        1,
        11,
        3,
        23,
        "Pay slowed, but which population? The mechanism through domestic prices is credible.",
    ),
    3: (
        0,
        7,
        1,
        19,
        "Segment levels do not compute either change. Direction without the next comparable base.",
    ),
    4: (
        3,
        13,
        2,
        21,
        "Both revisions and unemployment matter. A sector list alone is not a diffusion index. No magnitude for the contrary signal.",
    ),
    6: (
        0,
        11,
        2,
        23,
        "Sticky pay is a description. The link to pricing does not substitute for the corresponding series.",
    ),
    8: (
        0,
        15,
        2,
        17,
        "Elevated gives no trend. The lending channel is described without an economic hurdle.",
    ),
    9: (
        2,
        7,
        2,
        19,
        "Rounded current levels and direction. Low end helps, but the at-risk receipts are not bounded.",
    ),
    11: (
        0,
        11,
        2,
        17,
        "Earlier guidance is not a price trend. Separate a pause from a cut and tie the threshold to lending.",
    ),
    12: (
        4,
        7,
        3,
        19,
        "Both pairs are comparable. Low-end guidance gives a useful hurdle. Quantify the customer acceptance exposure.",
    ),
    13: (
        0,
        9,
        2,
        13,
        "Data Center mix is not its incremental share. Separate launch availability from margin pressure.",
    ),
    15: (
        3,
        9,
        2,
        15,
        "Prior bookings help. Distinguish order deferral from customer cancellation before treating delays as disconfirming.",
    ),
    16: (
        3,
        9,
        2,
        23,
        "Value is conditional on migration. Translate review duration into a deadline rather than a generic delay risk.",
    ),
    18: (
        0,
        9,
        1,
        15,
        "External visit estimates cannot supply transaction count or average spend. The reversal is too close to the outcome.",
    ),
    19: (
        2,
        17,
        1,
        21,
        "Network migration is specific. Another delay would reinforce the call. Specify what speeds clearance.",
    ),
    24: (
        0,
        11,
        2,
        17,
        "Alternative combinations do not give the two realised rates. Channel shifts make the leading read less diagnostic.",
    ),
    25: (
        2,
        7,
        0,
        17,
        "The changes survive. The actual group decline and next-quarter break-even amount are missing.",
    ),
    26: (
        0,
        15,
        3,
        21,
        "Gasoline is not all energy. Competing shelter and service pressures are decision relevant.",
    ),
    30: (
        2,
        13,
        1,
        21,
        "Good economics but no quantified net gain. Formal approvals themselves give little advance warning.",
    ),
}
# Historical, post-hoc reference policies only. No fitted point forecasts.
REFERENCE = {
    "banks": ("up", "repeat the current change"),
    "prices": ("unchanged", "no rate change"),
    "sterling": ("unchanged", "repeat the current hold"),
    "retail": ("down", "continue negative comparable sales"),
    "accelerators": (
        "up",
        "use the issuer's next-quarter sales guidance versus current revenue",
    ),
    "equipment": (
        "up",
        "use the issuer's next-quarter sales guidance versus current revenue",
    ),
    "payments": ("on-time", "use management's closing window"),
    "devices": ("no", "carry the latest segment offset outcome forward"),
    "employment": (
        "below",
        "continue the payroll slowdown against the revised preceding month",
    ),
}


def binding(recordings):
    counts = Counter()
    for b in recordings.values():
        for snapshot in b["reviews"]:
            lines = snapshot["memo"].splitlines()
            for rows in snapshot["blocks"].values():
                for row in rows:
                    quote = row["text"]
                    if len(quote) < 12:
                        continue
                    counts["positive"] += 1
                    if not w.witnessed(quote, rows, lines):
                        counts["false_rejection"] += 1
                    other = [x for x in rows if x != row and quote not in x["text"]]
                    for bad, target in [
                        (quote, []),
                        (quote + " unrelated", rows),
                        (quote, other),
                    ]:
                        counts["negative"] += 1
                        if w.witnessed(bad, target, lines):
                            counts["false_approval"] += 1
    require(
        not counts["false_approval"] and not counts["false_rejection"],
        "Quote controls failed",
    )
    return {
        **counts,
        "false_approval": 0,
        "false_rejection": 0,
        "scope": "Exact local quotation presence only. These mechanical perturbations share parents. No semantic or independent precision estimate.",
    }


def research(root):
    ledger, trace = frozen(root)
    originals = read(P / "development.json")["attempts"]
    rows = {}
    audit = Counter()
    for i, k in enumerate(sorted(trace), 1):
        rec = originals[k]
        ticket = ledger[k]["ticket"]
        case = ticket["case"]
        require((i in NOTES) == rec["released"], "Release set differs")
        mark = rows[k] = {
            "items": TESTS[case],
            "available": i in NOTES,
            "marks": [0, 0],
            "evidence": [],
        }
        if i in NOTES:
            h, l1, f, l2, reason = NOTES[i]
            journal = trace[k]["reviews"][-1]
            text = journal["memo"]
            require(len(text) <= 12000, "Inspect visible limit")
            mark.update(
                {
                    "marks": [h, f],
                    "reason": reason,
                    "memo_sha256": digest(text.encode()),
                }
            )
            for n in [l1, l2]:
                s = text.splitlines()[n - 1]
                require("[P" in s, "Missing cited claim in retrospective assessment")
                mark["evidence"].append({"line": n, "visible_prefix": s[:60]})
            audit["released"] += 1
            audit["released_zeros"] += int(not h) + int(not f)
            audit["both_substantive"] += int(h >= 3 and f >= 3)
        audit["all_zero_items"] += mark["marks"].count(0)
        audit["historical"] += mark["marks"][0]
        audit["forward"] += mark["marks"][1]
    # Resolve once per event, using first released assignment in recorded series
    # order. Repeated correct directions are retained for accounting only.
    events = {}
    seen = read(P / "resolutions.json")
    for rev in ("discovery", "extension", "challenge", "revision", "recovery"):
        grades = read(P / (rev + "-review.json"))
        require(
            digest((P / (rev + "-review.json")).read_bytes())
            == seen[rev]["review_sha256"],
            "Changed pre-outcome grades",
        )
        for k in sorted(rows):
            if k.split("/")[0] != rev or not rows[k]["available"]:
                continue
            _, arm, c, _ = k.split("/")
            actual = seen[rev]["events"][c]
            require(
                day(actual["available"]) > day(ledger[k]["ticket"]["cutoff"]),
                "Invalid outcome time",
            )
            ref, rationale = REFERENCE[c]
            call = grades["grades"][c + "/" + arm]["call"]
            require(ref in actual["options"], "Bad baseline")
            events.setdefault(
                c,
                {
                    "first": k,
                    "call": call,
                    "benchmark": ref,
                    "rule": rationale,
                    "later": actual["direction"],
                    "source": actual["url"],
                },
            )
    require(len(events) == 9, "Missing event")
    raw = (history.RESULTS / "answers.jsonl").read_bytes()
    require(digest(raw) == history.SUBMISSION, "Original V1 changed")
    old = [json.loads(s) for s in raw.splitlines()]
    negative = []
    for number, n, phrase, reason in [
        (66, 16, "unverified", "No sourced cost range to support extension economics."),
        (
            67,
            16,
            "Q4",
            "No comparable demand bridge between the expansion, retail and employment.",
        ),
        (
            319,
            18,
            "unverified",
            "The quoted premise gives no dated insider transaction evidence.",
        ),
    ]:
        memo = old[number - 1]["report"][:12000]
        line = memo.splitlines()[n - 1]
        require(phrase in line, "V1 negative control drift")
        negative.append(
            {
                "row": number,
                "line": n,
                "fragment": line[:83],
                "item_mark": 0,
                "why": reason,
            }
        )
    return {
        "scope": "Unblinded, retrospectively selected stress items. Separate from the original marks and from official scores. Negative examples show the gap, not its prevalence.",
        "rows": rows,
        "totals": dict(audit),
        "references": events,
        "v1_controls": negative,
        "binding": binding(trace),
    }


if __name__ == "__main__":
    require(getattr(sys, "thesistape_offline", False), "Missing guard")
    print(json_bytes(research(Path(sys.argv[1]))).decode(), end="")
