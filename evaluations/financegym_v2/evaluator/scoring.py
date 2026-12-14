"""Import a human's blinded, evidence-linked grades without calling a grading model."""

import json
import re
from decimal import Decimal
from pathlib import Path

from scripts.sol_baseline import json_bytes

from ..evidence import day, digest, editions
from ..pilot import paired_gate
from ..workflow import FORECAST_LABELS

HERE = Path(__file__).resolve().parent
FORECAST = ("direction", "mechanism", "horizon", "alternative", "reversal")


def score_sheets(packets, allocation):
    criteria = json.loads((HERE / "criteria.json").read_bytes())
    sources = {row["id"]: row for row in editions()}
    if packets.keys() != allocation.keys():
        raise ValueError("Blind key mismatch")
    sheets = {}
    for alias, packet in packets.items():
        criteria_pre = criteria[allocation[alias]["case"]]
        if any(
            day(sources[c[0]]["available"]) > day(packet["cutoff"])
            for c in criteria_pre
        ):
            raise ValueError("Scoring source postdates the report cutoff")
        sheets[alias] = {
            "memo_sha256": digest(packet["memo"].encode()),
            "pre": [
                {
                    "criterion": c[3],
                    "source": c[0],
                    "page": c[1],
                    "source_url": sources[c[0]]["url"] + f"#page={c[1]}",
                    "edition_sha256": sources[c[0]]["sha256"],
                    "source_quote": c[2],
                    "points": None,
                    "witness": "",
                }
                for c in criteria_pre
            ],
            "forecast": {k: {"points": None, "witness": ""} for k in FORECAST},
            "predicted_direction": None,
        }
    return sheets


def visible_prose(memo):
    sections = {"Answer": [], "Outlook": [], "Checked calculations": []}
    base_case = []
    section = None
    for line in memo.splitlines():
        if line.startswith("#"):
            section = line.removeprefix("## ")
        elif section in sections:
            # Both patterns match markup emitted by workflow.assemble.
            text = re.sub(r"\[[^\]]+\]\(<[^>]+>\)", "", line)
            text = re.sub(r"^\*\*[^*]+\*\*\s*", "", text).strip()
            if text:
                sections[section].append(text)
                if section == "Outlook" and line.startswith(
                    f"**{FORECAST_LABELS['base_case']}.** "
                ):
                    base_case.append(text)
    return sections, base_case


def points(item, lines):
    val, witness = item["points"], item["witness"]
    if type(val) is not int or val not in range(5) or not isinstance(witness, str):
        raise ValueError("Expected an integer from 0 to 4 and a text witness")
    if val and (
        witness != witness.strip()
        or len(re.findall(r"[^\W_]+", witness)) < 2
        or not any(ch.isalpha() for ch in witness)
        or not any(witness in line for line in lines)
    ):
        raise ValueError(
            "Positive grade requires a verbatim prose witness in the relevant report section"
        )
    return val


def validate_grades(packets, allocation, sheets):
    """Validate a reader's judgments before opening the outcome key."""
    template = score_sheets(packets, allocation)
    if set(sheets) != set(template):
        raise ValueError("Incomplete blinded cohort")
    grades = {}
    for alias, packet in packets.items():
        sheet = sheets[alias]
        if (
            set(sheet) != set(template[alias])
            or sheet["memo_sha256"] != template[alias]["memo_sha256"]
        ):
            raise ValueError("Grading sheet does not match frozen memo")
        if len(sheet["pre"]) != len(template[alias]["pre"]) or set(
            sheet["forecast"]
        ) != set(FORECAST):
            raise ValueError("Missing evaluation items")
        for given, expected in zip(sheet["pre"], template[alias]["pre"], strict=True):
            if set(given) != set(expected) or any(
                given[k] != expected[k] for k in expected.keys() - {"points", "witness"}
            ):
                raise ValueError("Pre-cutoff criterion changed")
        if any(
            set(item) != {"points", "witness"} for item in sheet["forecast"].values()
        ):
            raise ValueError("Forecast grade fields changed")
        pred = sheet["predicted_direction"]
        if pred not in {"lower", "within", "higher", "undetermined"}:
            raise ValueError("Missing coded base-case direction")
        prose, base_case = visible_prose(packet["memo"])
        pre = sum(
            points(
                it, prose["Answer"] + prose["Outlook"] + prose["Checked calculations"]
            )
            for it in sheet["pre"]
        ) / (4 * len(sheet["pre"]))
        forecast = sum(
            points(it, base_case if key == "direction" else prose["Outlook"])
            for key, it in sheet["forecast"].items()
        ) / (4 * len(FORECAST))
        if (pred == "undetermined") != (sheet["forecast"]["direction"]["points"] == 0):
            raise ValueError("Coded direction and witnessed direction grade disagree")
        grades[alias] = (pre, forecast, pred)
    return grades


def compare_grades(allocation, grades, receipt_costs, sheets_sha256):
    if set(grades) != set(receipt_costs) or set(grades) != set(allocation):
        raise ValueError("Incomplete blinded cohort")
    outcomes = json.loads((HERE / "outcomes.json").read_bytes())
    rows = []
    for alias, (pre, forecast, pred) in grades.items():
        actual = outcomes[allocation[alias]["case"]][3]
        correct = int(pred != "undetermined" and actual == pred)
        post = (forecast + correct) / 2
        rows.append(
            {
                **allocation[alias],
                "pre": pre,
                "post": post,
                "forecast_quality": forecast,
                "outcome_hit": correct,
                "cost_usd": str(Decimal(receipt_costs[alias])),
            }
        )
    return {
        "sheets_sha256": sheets_sha256,
        "rows": rows,
        "paired": paired_gate(
            rows, expected_ids=sorted({t["case"] for t in allocation.values()})
        ),
    }


def aggregate(packets, allocation, sheets, receipt_costs):
    grades = validate_grades(packets, allocation, sheets)
    return compare_grades(allocation, grades, receipt_costs, digest(json_bytes(sheets)))
