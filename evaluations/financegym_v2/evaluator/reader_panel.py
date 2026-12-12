"""Local grade arithmetic and masked development packets. No provider or official rubric."""

import argparse
import json
import random
import secrets
import statistics
from pathlib import Path

from scripts.sol_baseline import json_bytes

from ..__main__ import offline
from ..evidence import day, digest
from . import paired_web_grade

DATA = Path(__file__).parent / "paired_transfer"
AXES = ("pre", "post")
OUTLOOK = (
    "Give a dated, specific directional base case for the requested outcome and horizon.",
    "Connect the starting evidence to the mechanism, magnitude where justified and timing.",
    "Evaluate a competing explanation and an observable reason to change the call.",
)


def rubric_mean(scores):
    """Each item has the same number of judges. Normalise per question before pooling."""
    if not scores or not scores[0]:
        raise ValueError("Undefined item score")
    if any(
        len(item) != len(scores[0])
        or any(type(n) is not int or not 0 <= n <= 4 for n in item)
        for item in scores
    ):
        raise ValueError("Invalid judge count or mark")
    return sum(sum(item) for item in scores) / (len(scores) * len(scores[0]) * 4)


def question(grades):
    if set(grades) != set(AXES) or not all(grades.values()):
        raise ValueError("Both local axes are mandatory")
    return {
        **{k: rubric_mean(grades[k]) for k in AXES},
        "overall": rubric_mean(grades["pre"] + grades["post"]),
    }


def uncertainty(values, *, seed=42, draws=1000):
    if not values or draws < 40:
        raise ValueError("Insufficient observations or bootstrap draws")
    rng = random.Random(seed)
    n = len(values)
    samples = sorted(
        sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(draws)
    )
    return {
        "n": n,
        "mean": sum(values) / n,
        "se": statistics.stdev(values) / n**0.5 if n > 1 else None,
        "interval": [samples[int(draws * 0.025)], samples[int(draws * 0.975)]],
        "lower_one_sided": samples[int(draws * 0.05)],
    }


def paired(left, right):
    if not left or set(left) != set(right):
        raise ValueError("Include every registered event, even when an arm failed")
    # Mirror the public order of operations too. Subtracting before division changes rounding.
    keys = sorted(left)
    n = len(keys)
    rng = random.Random(42)

    def gap(ids):
        return sum(left[i] for i in ids) / n - sum(right[i] for i in ids) / n

    samples = sorted(
        gap([keys[rng.randrange(n)] for _ in range(n)]) for _ in range(1000)
    )
    return {
        "n": n,
        "mean": gap(keys),
        "interval": [samples[25], samples[975]],
        "lower_one_sided": samples[50],
        "se": statistics.stdev(left[k] - right[k] for k in keys) / n**0.5
        if n > 1
        else None,
    }


def packet(questions, rubrics, reports, arms, *, salt):
    """Blinded aliases are independent across events. Give the reader only the first object."""
    if not salt or len(set(arms)) != len(arms) or not arms:
        raise ValueError("Distinct arms and a private salt are required")
    if len({r["case"] for r in questions}) != len(questions) or set(reports) != {
        (q["case"], a) for q in questions for a in arms
    }:
        raise ValueError("Missing or duplicated intake")
    key, rows = {}, {}
    for q in questions:
        case = q["case"]
        spec = rubrics[case]
        if day(spec["available"]) > day(q["cutoff"]) or not spec["source"].startswith(
            "https://"
        ):
            raise ValueError("Undated or future evidence guide")
        for arm in arms:
            label = digest(json_bytes([salt, case, arm]))[:16]
            state, text = reports[case, arm]
            if state not in {
                "complete",
                "qualified",
                "failed",
                "withheld",
                "unattempted",
            }:
                raise ValueError("Unknown release status")
            if state not in {"complete", "qualified"}:
                text = ""
            elif not text.strip():
                raise ValueError("Released empty report")
            key[label] = (case, arm)
            rows[label] = {
                "question": q["question"],
                "cutoff": q["cutoff"],
                "report": text[:12000],
                "report_hash": digest(text.encode()),
                "source": spec["source"],
                "criteria": {"pre": spec["pre"], "post": list(OUTLOOK)},
            }
    return dict(sorted(rows.items())), key


def blank(rows):
    return {
        label: {
            axis: [
                {"mark": None, "quote": "", "reason": "", "source_check": ""}
                for _ in row["criteria"][axis]
            ]
            for axis in AXES
        }
        for label, row in rows.items()
        if row["report"]
    }


def score(rows, forms):
    """Independent readers grade before reveal. Fail closed on absent reports and incomplete grading."""
    expected = set(blank(rows))
    if not forms or any(set(form) != expected for form in forms):
        raise ValueError("Each reader must grade the full released set")
    result = {}
    for label, row in rows.items():
        marks = {}
        for axis in AXES:
            n = len(row["criteria"][axis])
            if not row["report"]:
                marks[axis] = [[0] * len(forms) for _ in range(n)]
                continue
            marks[axis] = [[] for _ in range(n)]
            for form in forms:
                if set(form[label]) != set(AXES) or len(form[label][axis]) != n:
                    raise ValueError("Missing criterion")
                for idx, item in enumerate(form[label][axis]):
                    grade = item["mark"]
                    if (
                        type(grade) is not int
                        or not 0 <= grade <= 4
                        or not item["reason"].strip()
                    ):
                        raise ValueError("Missing mark or rationale")
                    if grade and (
                        len(item["quote"].strip()) < 8
                        or item["quote"] not in row["report"]
                    ):
                        raise ValueError("Quote must be visible to the reader")
                    if grade >= 3 and not item["source_check"].strip():
                        raise ValueError(
                            "Substantive marks require a documented evidence check"
                        )
                    marks[axis][idx].append(grade)
        result[label] = question(marks)
    return result


def write_new(path, data):
    with path.open("xb") as f:
        f.write(json_bytes(data))


def main():
    offline()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--grades", type=Path, nargs="+")
    args = parser.parse_args()
    folder = args.directory
    if not args.grades:
        rows, key = packet(
            json.loads((DATA / "questions.json").read_bytes()),
            json.loads((DATA / "rubric.json").read_bytes()),
            paired_web_grade.terminal_reports(),
            ("single", "team"),
            salt=secrets.token_hex(24),
        )
        folder.mkdir(parents=True, exist_ok=False)
        reader = folder / "for-reader"
        reader.mkdir()
        write_new(reader / "reports.json", rows)
        write_new(reader / "marks.json", blank(rows))
        write_new(
            folder / "private.json", {"key": key, "digest": digest(json_bytes(rows))}
        )
        print(
            f"Prepared {len(rows)} masked slots, {len(blank(rows))} released. No grades."
        )
        return
    private = json.loads((folder / "private.json").read_bytes())
    raw = (folder / "for-reader/reports.json").read_bytes()
    if digest(raw) != private["digest"]:
        raise ValueError("Reader material changed")
    raw_forms = [p.read_bytes() for p in args.grades]
    if len({(p.stat().st_dev, p.stat().st_ino) for p in args.grades}) != len(raw_forms):
        raise ValueError("Repeated grade file")
    results = score(json.loads(raw), [json.loads(b) for b in raw_forms])
    by_arm = {}
    for label, (case, arm) in private["key"].items():
        by_arm.setdefault(arm, {})[case] = results[label]
    summary = {
        "scores": by_arm,
        "paired_team_minus_single": {
            k: paired(
                {c: r[k] for c, r in by_arm["team"].items()},
                {c: r[k] for c, r in by_arm["single"].items()},
            )
            for k in (*AXES, "overall")
        },
        "grades_sha256": list(map(digest, raw_forms)),
    }
    write_new(folder / "local-scores.json", summary)


if __name__ == "__main__":
    main()
