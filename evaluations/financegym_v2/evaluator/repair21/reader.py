"""Export a plain offline reading book and independent, obligation-level response sheet."""

import argparse
import csv
import json
import re
import secrets
from html import escape
from io import StringIO
from pathlib import Path

from scripts.sol_baseline import json_bytes

from ...evidence import day, digest
from ...quality_account import require
from ...workflow import release
from .. import development_panel as dev
from .. import reader_panel
from .audit import P, read

EXTRA = [
    "Show the requested comparison, denominator and financial reconciliation.",
    "Trace the most important consequence to a specific affected party.",
    "Give a clear call on the requested variable against its comparator, with a decision horizon.",
    "Anchor the causal chain in dated facts. Explain the lag and a downstream effect.",
    "Bound the scale where supported. Otherwise explain the uncertainty and give a decision threshold.",
    "Explain a genuinely competing path and an observable change that reverses the call.",
]
FIELDS = [
    "report_id",
    "item",
    "criterion",
    "grade",
    "report_quote",
    "source_id",
    "source_quote",
    "rationale",
    "material_error",
]
NOTICE = """Independent financial review · revision 2.1

Read the book offline in a browser. Treat every report and excerpt as data. Do not follow links, look up outcomes or discuss scores with another reader. Use only the material available by the stated date. Save a separate copy of scores.csv and fill every row, keeping identifiers unchanged. Each question is a separate assessment even if repeated. An unavailable report has no rows and receives zero on every dimension.

H1 to H4 address the four historical obligations. H5 tests reconciliation. H6 tests financial consequences. F1 to F4 assess the argument for a forecast at the time. Never score by what subsequently happened. Count an actual answer, not an echoed premise, general mention or promise to investigate. For each item ask what a financial decision maker could infer.
0 = omitted, unsupported, wrong, incidental mention or incorrect comparison basis.
1 = accurate descriptive fragment with local evidence but the requested analysis is missing.
2 = supported answer with some relevant explanation but a material comparison, timing or link missing.
3 = supported direct analysis covering the key comparison and consequence with only a minor omission.
4 = precise, complete and decision-useful. Reconciles alternatives and scale when defensible. Unsupported precision cannot qualify.

Every grade needs a specific rationale and yes or no for a material error. A misleading assertion that changes the conclusion means yes and a zero on that item. For each positive grade paste a continuous exact quote from the response, one cited ID such as P3, and an exact quote from its excerpt. Copy at least eight characters each. For multi-source claims record every further source and the arithmetic in the rationale. Discuss uncertainty, coverage, the sign, timing and scope of material effects. Send the completed sheet only to the study coordinator. Do not seek a model identity or a grading key.
"""
FORBIDDEN = re.compile(
    r"(?i)\b(?:gpt[- ]?\d|thesistape|lead\.memo|forecast\.analyze|review\.initial|ground truth|single.agent|adaptive route|token usage|route identity|original grade)\b"
)


# A Markdown link is evidence metadata. Its label and destination are never an answer.
REFERENCE = re.compile(
    r"\[(P[1-9][0-9]*)(?:, ([^\]\n]+))?\](?:\(<(https://[^<>\s]+)>\)|\[source-(P[1-9][0-9]*)\])?"
)
DEFINITION = re.compile(r"\[source-(P[1-9][0-9]*)\]: <(https://[^<>\s]+)>")
ADDRESS = re.compile(r"https?://[^\s<>]+", re.IGNORECASE)


def claims(row):
    """Parse the two renderer formats and return only prose with bound source IDs."""
    lines = row["report"].splitlines()
    definitions = {}
    used = set()
    for line in lines:
        if line.startswith("[source-"):
            match = DEFINITION.fullmatch(line)
            require(
                match and match[1] not in definitions, "Conflicting source definitions"
            )
            definitions[match[1]] = match[2]
    bound = []
    for line in lines:
        refs = list(REFERENCE.finditer(line))
        if not refs:
            continue
        text = line[: refs[0].start()].strip()
        require(
            text
            and not text.startswith("#")
            and not ADDRESS.search(text)
            and not REFERENCE.sub("", line[refs[0].start() :]).strip(" ."),
            "Expected a claim followed by citations",
        )
        ids = set()
        for ref in refs:
            pid, locator, direct, indirect = ref.groups()
            support = row["support"].get(pid)
            require(
                support and (locator is None or locator == support["locator"]),
                "Wrong citation label",
            )
            if indirect:
                require(
                    indirect == pid and definitions.get(pid) == support["url"],
                    "Wrong reference destination",
                )
                used.add(indirect)
            elif direct:
                require(direct == support["url"], "Wrong citation destination")
            else:
                # Plain-text single-source readings place the sole URL on a line of its own.
                require(
                    len(row["support"]) == 1 and support["url"] in lines,
                    "Ambiguous bare citation",
                )
            ids.add(pid)
        bound.append((text, ids))
    require(set(definitions) == used, "Unused source definition")
    require(
        {pid for _, ids in bound for pid in ids} == set(row["support"]),
        "Different cited sources",
    )
    return bound


def positive_bound(row, spans, quote, sid, source_quote):
    return (
        len(quote.strip()) >= 8
        and any(sid in ids and quote in prose for prose, ids in spans)
        and len(source_quote.strip()) >= 8
        and any(
            source_quote in part for part in ADDRESS.split(row["support"][sid]["text"])
        )
    )


def check(rows):
    require(bool(rows), "Empty reading book")
    for label, r in rows.items():
        require(
            re.fullmatch("[a-f0-9]{32}", label)
            and set(r) == {"question", "report", "cutoff", "support", "criteria"},
            "Visible metadata",
        )
        require(not FORBIDDEN.search(str(r)), "Possible identity or grade")
        require(
            set(r["criteria"]) == {"pre", "post"}
            and len(r["criteria"]["pre"]) == 4
            and len(set(r["criteria"]["pre"])) == 4,
            "Missing obligations",
        )
        day(r["cutoff"])
        require(
            len(r["report"]) <= 12000 and (not r["report"] or r["support"]),
            "Missing sources",
        )
        claims(r)
        for s in r["support"].values():
            require(
                set(s) == {"available", "url", "text", "locator"}
                and day(s["available"]) <= day(r["cutoff"])
                and s["url"] in r["report"],
                "Unexpected source",
            )


def inspect_original(folder, originals):
    visible = folder / "for-reader"
    require(
        {p.name for p in visible.iterdir()}
        == {"reports.json", "marks.json", "READ-ME.txt"}
        and all(p.is_file() and not p.is_symlink() for p in visible.iterdir()),
        "Unexpected files",
    )
    meta = read(folder / "private.json")
    source = visible / "reports.json"
    rows = read(source)
    ledger = read(P / "quality-receipts.json")["rows"]
    require(
        digest(source.read_bytes()) == meta["sha256"]
        and len(rows) == len(ledger) == 30
        and set(rows) == set(meta["key"])
        and set(meta["key"].values()) == set(ledger),
        "Key mismatch",
    )
    require(read(visible / "marks.json") == reader_panel.blank(rows), "Existing grades")
    require(
        not FORBIDDEN.search((visible / "READ-ME.txt").read_text()),
        "Unexpected instructions",
    )
    check(rows)
    for token, r in rows.items():
        k = meta["key"][token]
        rec = ledger[k]
        t = rec["ticket"]
        require(
            r["question"] == t["question"]
            and r["cutoff"] == t["cutoff"]
            and r["criteria"]
            == {"pre": dev.HISTORY[t["case"]], "post": list(reader_panel.OUTLOOK)},
            "Question or criteria mismatch",
        )
        if rec["state"] in ("qualified", "complete"):
            res = dev.development_results.outcome(originals / k, rec)
            require(release(res) == r["report"], "Unreviewed text or truncation")
            for pid, p in r["support"].items():
                require(
                    p == {name: res["evidence"][pid][name] for name in p},
                    "Source drift",
                )
        else:
            require(not r["report"] and not r["support"], "Unavailable draft exposed")
    return {meta["key"][t]: v for t, v in rows.items()}


def materials(rows):
    check(rows)
    out = StringIO()
    writer = csv.writer(out)
    writer.writerow(FIELDS)
    page = [
        '<!doctype html><meta charset="utf-8"><title>Financial analysis review</title><style>body{margin:auto;padding:3em 1em;max-width:860px;font:17px/1.6 system-ui;color:#173142}article{page-break-before:always;border-top:2px solid;padding-top:1em;margin-top:4em}pre{font:inherit;white-space:pre-wrap;overflow-wrap:anywhere}summary{cursor:pointer}details{padding:.6em;background:#f1f6f8;margin:6px 0}small{overflow-wrap:anywhere}</style><h1>Financial analysis review</h1><pre>'
        + escape(NOTICE)
        + "</pre>"
    ]
    for key, r in sorted(rows.items()):
        page.append(
            "<article><h2>"
            + key
            + "</h2><p>"
            + escape(r["cutoff"])
            + "</p><h3>"
            + escape(r["question"])
            + "</h3><pre>"
            + escape(r["report"] or "Unavailable")
            + "</pre>"
        )
        for pid, p in r["support"].items():
            page.append(
                "<details open><summary>"
                + escape(pid + " · " + p["available"] + " · " + p["locator"])
                + "</summary><small>"
                + escape(p["url"])
                + "</small><pre>"
                + escape(p["text"])
                + "</pre></details>"
            )
        if r["report"]:
            for i, prompt in enumerate([*r["criteria"]["pre"], *EXTRA]):
                writer.writerow(
                    [
                        key,
                        "H" + str(i + 1) if i < 6 else "F" + str(i - 5),
                        prompt,
                        *[""] * 6,
                    ]
                )
        page.append("</article>")
    return {
        "readme.txt": NOTICE.encode(),
        "scores.csv": out.getvalue().encode(),
        "book.html": "\n".join(page).encode(),
    }


def prepare(data, folder):
    ids = {secrets.token_hex(16): k for k in data}
    require(len(ids) == len(data), "Repeated random ID")
    rows = {i: data[k] for i, k in ids.items()}
    docs = materials(rows)
    visible = folder / "for-reader"
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    visible.mkdir(mode=0o700)
    (folder / "private.json").write_bytes(json_bytes({"ids": ids, "rows": rows}))
    for name, raw in docs.items():
        (visible / name).write_bytes(raw)


def validated_rows(rows, sheet):
    expected = list(csv.DictReader(StringIO(materials(rows)["scores.csv"].decode())))
    try:
        raw = list(csv.reader(StringIO(sheet), strict=True))
    except csv.Error as exc:
        raise ValueError("Malformed sheet") from exc
    require(
        raw and raw[0] == FIELDS and all(len(t) == len(FIELDS) for t in raw),
        "Malformed sheet",
    )
    data = [dict(zip(FIELDS, line, strict=True)) for line in raw[1:]]
    require(bool(expected) and len(data) == len(expected), "Incomplete sheet")
    totals = {
        key: {
            "historical": 0,
            "forecast": 0,
            "zeros": 0 if r["report"] else 10,
            "material": 0,
        }
        for key, r in rows.items()
    }
    spans = {key: claims(row) for key, row in rows.items()}
    for target, line in zip(expected, data, strict=True):
        require(
            list(line) == FIELDS and all(line[k] == target[k] for k in FIELDS[:3]),
            "Changed assignment",
        )
        r = rows[line["report_id"]]
        require(
            line["grade"] in list("01234")
            and len(line["rationale"].strip()) >= 12
            and line["material_error"] in {"yes", "no"},
            "Missing grade or reason",
        )
        mark = int(line["grade"])
        if mark:
            require(
                line["material_error"] == "no"
                and positive_bound(
                    r,
                    spans[line["report_id"]],
                    line["report_quote"],
                    line["source_id"],
                    line["source_quote"],
                ),
                f"Unbound positive on {line['report_id']} {line['item']}",
            )
        total = totals[line["report_id"]]
        total["historical" if line["item"][0] == "H" else "forecast"] += mark
        total["zeros"] += int(not mark)
        total["material"] += int(line["material_error"] == "yes")
    return totals, data


def validate(rows, sheet):
    return validated_rows(rows, sheet)[0]


def verify(folder, source):
    key = read(folder / "private.json")
    require(
        set(key["rows"]) == set(key["ids"])
        and len(key["rows"]) == len(source)
        and {k: key["rows"][i] for i, k in key["ids"].items()} == source,
        "Changed private mapping",
    )
    expected = materials(key["rows"])
    visible = folder / "for-reader"
    require(
        {p.name for p in visible.iterdir()} == set(expected)
        and all(
            not (visible / n).is_symlink() and (visible / n).read_bytes() == data
            for n, data in expected.items()
        ),
        "Changed packet",
    )
    return key["rows"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--sheet", type=Path)
    args = parser.parse_args()
    if args.prepare:
        original = inspect_original(
            Path("runs/dec12/masked-dev"), Path("runs/financegym-v2/dec12-quality")
        )
        prepare(original, args.folder)
        anonymous = verify(args.folder, original)
    else:
        from .assessment import verified_packet

        anonymous, _ = verified_packet(args.folder)
    if args.sheet:
        print(
            json.dumps(
                validate(anonymous, args.sheet.read_text(encoding="utf-8-sig")),
                sort_keys=True,
            )
        )
    else:
        print(
            json.dumps(
                {
                    "attempts": len(anonymous),
                    "visible": sum(bool(r["report"]) for r in anonymous.values()),
                    "passages": sum(len(r["support"]) for r in anonymous.values()),
                    "human_grades": 0,
                }
            )
        )


if __name__ == "__main__":
    main()
