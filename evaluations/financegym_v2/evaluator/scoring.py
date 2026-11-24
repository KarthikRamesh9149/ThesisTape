"""Import a human's blinded, evidence-linked grades without calling a grading model."""

import hashlib
import json
from decimal import Decimal
from pathlib import Path

from scripts.sol_baseline import json_bytes

from ..evidence import digest
from ..pilot import paired_gate

HERE = Path(__file__).resolve().parent
FORECAST = ("direction", "mechanism", "horizon", "alternative", "reversal")


def score_sheets(packets, allocation):
    criteria = json.loads((HERE / "criteria.json").read_bytes())
    if packets.keys() != allocation.keys():
        raise ValueError("Blind key mismatch")
    sheets = {}
    for alias, packet in packets.items():
        criteria_pre = criteria[allocation[alias]["case"]]["pre"]
        sheets[alias] = {
            "memo_sha256": digest(packet["memo"].encode()),
            "pre": [
                {
                    "criterion": c[3],
                    "source": c[0],
                    "page": c[1],
                    "points": None,
                    "witness": "",
                }
                for c in criteria_pre
            ],
            "forecast": {k: {"points": None, "witness": ""} for k in FORECAST},
            "predicted_direction": None,
        }
    return sheets


def aggregate(packets, allocation, sheets, receipt_costs):
    """The outcome key can be opened after first-pass grade sheets and hashes are fixed."""
    template = score_sheets(packets, allocation)
    if set(sheets) != set(template) or set(receipt_costs) != set(template):
        raise ValueError("Incomplete blinded cohort")
    criteria = json.loads((HERE / "criteria.json").read_bytes())
    rows = []
    for alias, packet in packets.items():
        cid = allocation[alias]["case"]
        sheet = sheets[alias]
        if (
            set(sheet) != set(template[alias])
            or sheet["memo_sha256"] != template[alias]["memo_sha256"]
        ):
            raise ValueError("Grading sheet does not match frozen memo")
        actual = criteria[cid]["post"][3]

        def points(item, memo=packet["memo"]):
            val = item["points"]
            if (
                type(val) is not int
                or val not in range(5)
                or (
                    val and (not item["witness"].strip() or item["witness"] not in memo)
                )
            ):
                raise ValueError(
                    "Positive grade requires a verbatim report witness and a 0–4 integer"
                )
            return val

        if len(sheet["pre"]) != len(template[alias]["pre"]) or set(
            sheet["forecast"]
        ) != set(FORECAST):
            raise ValueError("Missing evaluation items")
        for given, expected in zip(sheet["pre"], template[alias]["pre"], strict=True):
            if any(given[k] != expected[k] for k in ("criterion", "source", "page")):
                raise ValueError("Pre-cutoff criterion changed")
        pred = sheet["predicted_direction"]
        if pred not in {"lower", "within", "higher", "undetermined"}:
            raise ValueError("Missing coded base-case direction")
        pre = sum(points(it) for it in sheet["pre"]) / (4 * len(sheet["pre"]))
        forecast = sum(points(it) for it in sheet["forecast"].values()) / (
            4 * len(FORECAST)
        )
        # Even a correct guess needs an actual base-case witness before it earns direction credit.
        correct = int(
            bool(packet["memo"])
            and sheet["forecast"]["direction"]["points"] > 0
            and actual == pred
        )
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
        "sheets_sha256": hashlib.sha256(json_bytes(sheets)).hexdigest(),
        "rows": rows,
        "paired": paired_gate(
            rows, expected_ids=sorted({t["case"] for t in allocation.values()})
        ),
    }
