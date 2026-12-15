"""Offline cost sensitivity on the fixed development evidence. No model scores."""

import csv
import json
from collections import Counter, defaultdict
from decimal import Decimal as D
from hashlib import sha256
from io import StringIO
from pathlib import Path

from development import check, read_panels

CASES = "0e8e271e3bb6e66f82cdca7d0fcffe2387e2e793da2c9de8f1972d7198a8452a"
REQUESTS = "4dca44e7bad8743dcbb41198b608645ea6884d372b00c7a9742aaa1b044fd881"


def read(name, fingerprint):
    data = Path(__file__).with_name(name).read_bytes()
    check(sha256(data).hexdigest() == fingerprint, "Changed repair measurements")
    for row in csv.DictReader(StringIO(data.decode())):
        yield (int(row.pop("panel")), row.pop("event")), row


def observations():
    original = {
        (n, k): pair["adaptive"]
        for n, group in read_panels().items()
        for k, pair in group.items()
    }
    requests = defaultdict(dict)
    for key, row in read("repair-requests.csv", REQUESTS):
        stage = row["stage"]
        check(
            key in original and stage not in requests[key],
            "Unmatched or repeated request",
        )
        requests[key][stage] = row
    seen = set()
    for key, row in read("repair-cases.csv", CASES):
        check(key in original and key not in seen, "Unmatched or repeated event")
        seen.add(key)
        case = original[key]
        data = Counter({k: int(v) for k, v in row.items()})
        check(
            0 <= data["direct_answers"] <= int(case["primary_direct"])
            and data["claims"] >= data["direct_answers"],
            "Invalid retained set",
        )
        check(
            0 <= data["lookups"] <= min(2, data["requested"])
            and 0 <= data["passages"] <= 4 * data["repair"],
            "Invalid gap allocation",
        )
        stages = {"lead.memo", "review.initial"}
        if data["repair"]:
            stages.update({"lead.revise", "review.recheck"})
        check(stages == requests[key].keys(), "Incomplete primary history")
        data["events"] = 1
        if case["released"] == "0":
            data["unreleased"] = 1
            data["with_answers"] = int(data["direct_answers"] > 0)
            data["retained_claims"] = data["claims"]
            data["retained_answers"] = data["direct_answers"]
        data["paid"] = D(case["cost_usd"])
        if data["source_gap"] or data["math_gap"]:
            check(case["initial"] == "withheld", "Unexpected primary disposition")
            data["excluded_cost"] = D(case["recovery_usd"])
            data["excluded_attempts"] = int(data["excluded_cost"] > 0)
            data["excluded_releases"] = int(case["released"])
        for stage, m in requests[key].items():
            a, b = int(m["before_bytes"]), int(m["after_bytes"])
            amount = D(m["input_usd"])
            check(
                a > 0 and b > 0 and 0 <= amount <= data["paid"], "Invalid request cost"
            )
            data["bytes_before"] += a
            data["bytes_after"] += b
            data["links"] += int(m["links"])
            data["priced_input"] += amount
            data["input_sensitivity"] += amount * (a - b) / a
            if stage == "lead.revise":
                data["writer_before"] += a
                data["writer_after"] += b
        check(
            data["priced_input"] <= D(case["lead_usd"]) + D(case["review_usd"]),
            "Input charge exceeds corresponding stage receipts",
        )
        yield key[0], data
    check(seen == set(original), "Missing development events")


def summaries():
    groups = defaultdict(Counter)
    for n, row in observations():
        groups["all"].update(row)
        if n in (24, 25):
            groups["last_eight_planned"].update(row)
        if n == 26:
            groups["supplementary"].update(row)
    for data in groups.values():
        rate = D(400) / data["events"]
        remaining = data["paid"] - data["excluded_cost"]
        data["historical_per_400"] = round(data["paid"] * rate, 2)
        data["skip_only_per_400"] = round(remaining * rate, 2)
        data["size_sensitivity_per_400"] = round(
            (remaining - data["input_sensitivity"]) * rate, 2
        )
    return groups


if __name__ == "__main__":
    print(json.dumps(summaries(), sort_keys=True, indent=2, default=str))
