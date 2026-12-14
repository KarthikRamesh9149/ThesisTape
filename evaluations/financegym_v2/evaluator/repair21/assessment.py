"""Offline checks and coordinator-only summaries for returned development sheets.

One or two independent readers must supply their own marks. Neither availability
nor common missing releases may be used to manufacture agreement.
"""

import argparse
import csv
import json
from collections import Counter, defaultdict
from io import StringIO
from pathlib import Path

from ...evidence import digest
from ...quality_account import require
from ...research_policy import LINK
from . import comparison_reader, reader, reader_form
from .audit import P, read

AXES = {
    "historical": tuple(f"H{i}" for i in range(1, 7)),
    "forecast": tuple(f"F{i}" for i in range(1, 5)),
}
ITEMS = AXES["historical"] + AXES["forecast"]


def proportion(x, n):
    return round(x / n, 6) if n else None


def distribution(marks):
    count = len(marks)
    points = sum(marks)
    covered = count - marks.count(0)
    return {
        "items": count,
        "points": points,
        "maximum": 4 * count,
        "score_pct": proportion(100 * points, 4 * count),
        "zeros": count - covered,
        "at_least_three": sum(v >= 3 for v in marks),
        "coverage_pct": proportion(100 * covered, count),
        "mean_when_addressed": proportion(points, covered),
    }


def summarize(entries, labels, missing):
    """Only invoked after validation. All attempted releases enter both denominators."""

    def marks(items):
        return [
            0 if key in missing else entries[key, item][0]
            for key in labels
            for item in items
        ]

    serious = [
        key for (key, _), (_, error) in entries.items() if key in labels and error
    ]
    return {
        "attempts": len(labels),
        "missing": len(missing.intersection(labels)),
        "material_items": len(serious),
        "reports_with_material_error": len(set(serious)),
        "axes": {name: distribution(marks(items)) for name, items in AXES.items()},
        "per_item": {item: distribution(marks((item,))) for item in ITEMS},
    }


def agreement(pairs):
    """Linearly weighted Cohen's kappa on grades 0-4, with no invented pairs."""
    n = len(pairs)
    a = Counter(left for left, _ in pairs)
    b = Counter(right for _, right in pairs)
    # Both mean distances are scaled by 1/4 in kappa. The scale cancels.
    expected = sum(a[i] * b[j] * abs(i - j) for i in a for j in b)
    observed = sum(abs(i - j) for i, j in pairs)
    exact = sum(i == j for i, j in pairs)
    return {
        "paired_marks": n,
        "same": exact,
        "exact_rate": proportion(exact, n),
        "difference_over_one": sum(abs(i - j) > 1 for i, j in pairs),
        "linear_weighted_kappa": proportion(expected - n * observed, expected),
    }


def cohorts(ids, ledger):
    """Group first attempts by original registration wave, never by a grade."""
    require(
        set(ids.values()) == set(ledger) and len(ids) == len(ledger),
        "Assignment mismatch",
    )
    first = defaultdict(dict)
    repeats = set()
    for key, path in ids.items():
        wave = path.split("/")[0]
        require(
            wave in {"challenge", "discovery", "extension", "recovery", "revision"},
            "Unknown wave",
        )
        if wave in {"recovery", "revision"}:
            repeats.add(key)
            continue
        ticket = ledger[path]["ticket"]
        event = ticket["case"]
        arm = ticket["arm"]
        require(arm not in first[event], "Duplicate first attempt")
        first[event][arm] = key
    whole = [s for s in first.values() if set(s) == {"adaptive", "single", "team"}]
    require(
        len(first) == 9 and len(repeats) == 6 and len(whole) == 6 and len(ids) == 30,
        "Historical population changed",
    )
    return {
        "all_attempts": set(ids),
        "first_attempts": set(ids) - repeats,
        "targeted_repeats": repeats,
        **{
            "matched_first_" + arm: {event[arm] for event in whole}
            for arm in ("single", "team", "adaptive")
        },
    }


def process(rows, groups, sheets):
    require(len(sheets) in (1, 2), "Supply one or two separate sheets")
    missing = {k for k, v in rows.items() if not v["report"]}
    results = []
    marks = []
    canonical = set()
    for raw in sheets:
        totals, lines = reader.validated_rows(rows, raw.decode("utf-8-sig"))
        version = digest(json.dumps(lines, sort_keys=True).encode())
        require(
            version not in canonical,
            "Duplicate response cannot count as a second reader",
        )
        canonical.add(version)
        entries = {
            (d["report_id"], d["item"]): (int(d["grade"]), d["material_error"] == "yes")
            for d in lines
        }
        marks.append(entries)
        results.append(
            {
                "returned_sha256": digest(raw),
                "reports": totals,
                "groups": {
                    name: summarize(entries, keys, missing)
                    for name, keys in groups.items()
                },
            }
        )
    disputes = []
    for key, item in sorted(marks[0]):
        assigned = [d[key, item] for d in marks]
        scores = [grade for grade, _ in assigned]
        if any(flag for _, flag in assigned) or max(scores) - min(scores) > 1:
            disputes.append(
                {
                    "report_id": key,
                    "item": item,
                    "marks": scores,
                    "material": [e for _, e in assigned],
                }
            )
    concordance = None
    if len(marks) == 2:
        left, right = marks
        require(set(left) == set(right), "Unequal graded population")
        concordance = {
            axis: agreement([(left[k][0], right[k][0]) for k in left if k[1] in items])
            for axis, items in {"all": ITEMS, **AXES}.items()
        }
    return {
        "sheets": results,
        "agreement_on_returned_items": concordance,
        "review_required": disputes,
        "independence_verified": False,
        "scope": "Local reader marks only. Confirm reviewer provenance separately. No official score or funding decision.",
    }


def exercise(rows):
    """Structural tests only. Never save fictional grades or report their totals."""
    supported = labels_rejected = addresses_rejected = 0
    for row in rows.values():
        spans = reader.claims(row)
        # Use the independent renderer pattern to enumerate the original inline
        # citations. A dropped paragraph must not shrink this test denominator.
        paragraphs = [
            (line, list(LINK.finditer(line)))
            for line in row["report"].splitlines()
            if LINK.search(line)
        ]
        require(len(paragraphs) == len(spans), "Changed original paragraph count")
        for (text, pids), (line, refs) in zip(spans, paragraphs, strict=True):
            require(
                text == line[: refs[0].start()].strip()
                and {ref[2] for ref in refs} == pids,
                "Changed original claim or citation",
            )
            for ref in refs:
                pid = ref[2]
                source = row["support"][pid]
                passage = max(reader.ADDRESS.split(source["text"]), key=len).strip()
                require(
                    reader.positive_bound(row, spans, text, pid, passage),
                    "Valid location rejected",
                )
                supported += 1
                require(
                    not reader.positive_bound(row, spans, "https://", pid, passage),
                    "URL accepted",
                )
                addresses_rejected += 1
                require(
                    not reader.positive_bound(
                        row,
                        spans,
                        ref[1],
                        pid,
                        passage,
                    ),
                    "Label accepted",
                )
                labels_rejected += 1
    invalid = list(csv.reader(StringIO(reader.materials(rows)["scores.csv"].decode())))
    for line in invalid[1:]:
        source = rows[line[0]]["support"]
        sid = next(iter(source))
        line[3:] = [
            "4",
            "https://",
            sid,
            source[sid]["text"][:25],
            "This is a URL and cannot count as supporting a claim.",
            "no",
        ]
    buf = StringIO()
    csv.writer(buf).writerows(invalid)
    try:
        reader.validate(rows, buf.getvalue())
    except ValueError as exc:
        require(
            str(exc).startswith("Unbound positive"),
            "Unexpected negative-control failure",
        )
    else:
        raise ValueError("Invalid control sheet was accepted")
    return {
        "claim_paragraphs": sum(len(reader.claims(row)) for row in rows.values()),
        "positive_locations": supported,
        "url_rejections": addresses_rejected,
        "label_rejections": labels_rejected,
        "invalid_sheet_rows": len(invalid) - 1,
        "whole_invalid_sheet_rejected": True,
    }


def verified_packet(folder):
    if len(read(folder / "private.json")["ids"]) == 12:
        # The size only routes the request. Verification also requires the pinned
        # mapping and original reviewed results, even for unavailable assignments.
        return comparison_reader.verify(folder)
    original = reader.inspect_original(
        Path("runs/dec12/masked-dev"), Path("runs/financegym-v2/dec12-quality")
    )
    rows = reader.verify(folder, original)
    ids = read(folder / "private.json")["ids"]
    return rows, cohorts(ids, read(P / "quality-receipts.json")["rows"])


def check_packet(rows, groups):
    return {
        "controls": exercise(rows),
        "cohort_sizes": {k: len(v) for k, v in groups.items()},
        "delivered_by_cohort": {
            name: sum(bool(rows[k]["report"]) for k in labels)
            for name, labels in groups.items()
        },
        "returned_sheets_checked": 0,
        "agreement": None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args_group = parser.add_mutually_exclusive_group(required=True)
    args_group.add_argument("--check", action="store_true")
    args_group.add_argument("--sheet", action="append", type=Path)
    args_group.add_argument("--form", type=Path, help="New standalone reader HTML file")
    args = parser.parse_args()
    rows, groups = verified_packet(args.folder)
    result = {
        "protocol": "paired-reader-2.1"
        if len(rows) == 12
        else "development-reader-2.1-quote-check-2",
        "assignments": len(rows),
        "delivered": sum(bool(r["report"]) for r in rows.values()),
        "book_sha256": digest((args.folder / "for-reader/book.html").read_bytes()),
        "key_sha256": digest((args.folder / "private.json").read_bytes()),
    }
    if args.check or args.form:
        result.update(check_packet(rows, groups))
        if args.form:
            result["form_sha256"] = reader_form.write(rows, args.folder, args.form)
    else:
        result.update(process(rows, groups, [p.read_bytes() for p in args.sheet]))
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
