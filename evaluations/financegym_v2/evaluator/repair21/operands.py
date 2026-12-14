"""Post-hoc evaluator only. Verify selected statement rows on the nine strict misses."""

import argparse
import json
import re
from decimal import ROUND_HALF_UP
from decimal import Decimal as D
from pathlib import Path

from scripts.sol_baseline import json_bytes

from ...evidence import digest
from ...quality_account import require
from ..filing_study import QUESTIONS, checked, corpus
from .audit import P, read

# Independently transcribed source rows, units and periods in reported order.
# Each tuple is checked as a continuous row in one selected span. No supplied
# values are passed to the research system. Total MGM revenue sits directly
# after reimbursed costs and before expenses, with no separate row label.
ROWS = {
    "02608": [
        (
            56,
            "millions",
            "2017 2016 2015",
            "Net earnings attributable to Best Buy Co., Inc. shareholders",
            "1,228 897 1,233",
        ),
        (56, "millions", "2017 2016 2015", "Revenue", "39,403 39,528 40,339"),
    ],
    "02981": [
        (65, "millions", "2021 2020 2019", "Operating income", "2,112 509 1,306"),
        (65, "millions", "2021 2020 2019", "Net sales", "14,082 11,303 11,503"),
    ],
    "03838": [
        (86, "thousands", "2020 2019", "Total net revenue", "9,497,578 4,713,500")
    ],
    "03849": [
        (
            67,
            "thousands",
            "2020 2019 2018",
            "Capital expenditures, net of construction payable",
            "(270,579) (739,006) (1,486,843)",
        ),
        (
            65,
            "thousands",
            "2020 2019 2018",
            "Reimbursed costs 244,949 436,887 425,492",
            "5,162,082 12,899,672 11,763,096",
        ),
    ],
    "04417": [(52, "millions", "2019", "Merchandise inventories", "5,409")],
    "04660": [
        (68, "thousands", "2016", "Total current assets", "1,001,425"),
        (68, "thousands", "2016", "Total current liabilities", "577,464"),
    ],
    "05915": [
        (302, "millions", "2018", "Total revenues", "194,579"),
        (304, "millions", "2018 2017", "Property and equipment, net", "11,349 10,292"),
    ],
    "07661": [
        (
            90,
            "thousands",
            "2020",
            "Net cash provided by operating activities",
            "381,603",
        )
    ],
    "10130": [
        (72, "millions", "2020 2019", "Accounts payable", "1,174 1,587"),
        (70, "millions", "2020", "Cost of sales", "7,772"),
        (72, "millions", "2020 2019", "Inventories, net (Note 6)", "2,438 2,320"),
    ],
}


def answer(key, x):
    a, *rest = x
    if key in ("02608", "02981", "03849"):
        # Cash outflows are negative in the filing. The ratio uses spending magnitude.
        return (
            sum(
                (abs(i) if key == "03849" else i) / j
                for i, j in zip(a, rest[0], strict=True)
            )
            * 100
            / 3
        )
    if key == "03838":
        return 100 * (a[0] / a[1] - 1)
    if key == "04417":
        return a[0]
    if key == "04660":
        return a[0] / rest[0][0]
    if key == "05915":
        return a[0] * 2 / sum(rest[0])
    if key == "07661":
        return a[0] / 1000
    require(key == "10130", "Unknown formula")
    cogs, inventory = rest
    return 365 * sum(a) / 2 / (cogs[0] + inventory[0] - inventory[1])


def compact(text):
    return re.sub(r"[\s$]", "", text.casefold())


def verify_row(page, units, periods, label, values, texts):
    # A row is not evidence of its year without a compatible heading.
    snippets = texts.get(str(page), [])
    pattern = r"\s*".join(re.escape(ch) for ch in compact(label))
    numbers = [re.escape(n).replace(r"\)", r"\s*\)") for n in values.split()]
    pattern += r"\s+" + r"\s+".join(numbers) + r"(?![\d,.])"
    row = False
    for s in snippets:
        text = " ".join(s.casefold().replace("$", " ").split())
        match = re.search(pattern, text)
        if not match:
            continue
        row = True
        heading = text[: match.start()]
        years = re.findall(r"\b(?:19|20)\d{2}\b", heading)
        if (
            re.search(r"\b" + units + r"\b", heading)
            and years[: len(periods.split())] == periods.split()
        ):
            return "row and heading"
    return "row only" if row else "absent"


def check_arm(key, texts):
    checks = [verify_row(*row, texts) for row in ROWS[key]]
    return {"checks": checks, "all": all(c == "row and heading" for c in checks)}


def replay(start, finish):
    meta = read(
        Path(__file__).resolve().parents[2] / "research/repair21/filing-comparison.json"
    )
    arms = {}
    for side, path, guide in [
        ("before", start, read(P / "filing-comparison.json")),
        ("after", finish, meta),
    ]:
        require(
            digest(path.read_bytes()) == guide["selection_sha256"][1],
            "Different selection",
        )
        arms[side] = {r["case"]: r["texts"] for r in read(path)["selection"]}
    answers = {
        q["financebench_id"]: q["answer"]
        for q in map(
            json.loads,
            checked(
                corpus.CACHE / "financebench_open_source.jsonl", QUESTIONS
            ).splitlines(),
        )
    }
    reports = {}
    require(
        sorted(
            x["case"][-5:]
            for x in meta["rows"]
            if not x["revised"]["all_text_witnesses"]
        )
        == sorted(ROWS),
        "Different residuals",
    )
    for k, rows in ROWS.items():
        cid = "financebench_id_" + k
        outcomes = {s: check_arm(k, arm[cid]) for s, arm in arms.items()}
        vectors = [
            [
                D(v.replace(",", "").replace("(", "-").rstrip(")"))
                for v in row[-1].split()
            ]
            for row in rows
        ]
        raw = answer(k, vectors)
        # The reference for 07661 reports millions with whole-million rounding.
        digits = (
            1
            if k in {"02608", "02981", "03838", "03849"}
            else 0
            if k in {"04417", "07661"}
            else 2
        )
        value = raw.quantize(D(1).scaleb(-digits), rounding=ROUND_HALF_UP)
        target = D(answers[cid].strip("%$").replace(",", ""))
        reports[k] = {
            "rows": rows,
            **outcomes,
            "source_calculation": str(raw),
            "rounded": str(value),
            "public_reference": answers[cid],
            "reproduced_with_selected_rows": bool(
                outcomes["after"]["all"] and value == target
            ),
        }
    return {
        "cases": reports,
        "scope": "Evaluator-specified formula and literal row checks on developer-inspected misses. No change to retrieval scores, no model use, no credit for missing heading or row.",
    }


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("before", type=Path)
    args.add_argument("after", type=Path)
    pair = args.parse_args()
    print(json_bytes(replay(pair.before, pair.after)).decode(), end="")
