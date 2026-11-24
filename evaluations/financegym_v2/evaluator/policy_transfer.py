"""Seal predictions before grading the prior audit period and a separate policy regime."""

import argparse
import csv
import io
import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes

from .. import policy_documents as documents
from ..evidence import digest, publisher_bytes
from ..gateway import direct_edition
from . import policy_study as study

# Scheduled decision dates from the Fed's annual meeting calendar. Two intervening
# emergency decisions are available as history after publication, never as January inputs.
SCHEDULES = {
    "2017-19": """20170201 20170315 20170503 20170614 20170726 20170920 20171101 20171213
    20180131 20180321 20180502 20180613 20180801 20180926 20181108 20181219
    20190130 20190320 20190501 20190619 20190731 20190918 20191030 20191211""",
    "2020": "20200129 20200429 20200610 20200729 20200916 20201105 20201216",
}
EMERGENCY = ("20200303", "20200315")


def dates(cohort):
    return [date.fromisoformat(s) for s in SCHEDULES[cohort].split()]


def outcome_url():
    return "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFEDTARU&cosd=2017-01-01&coed=2020-12-24"


def fetch(folder):
    scheduled = sorted(
        {*dates("2017-19"), *dates("2020"), *map(date.fromisoformat, EMERGENCY)}
    )
    records = []
    for year in sorted({d.year for d in scheduled}):
        calendar = study.public_bytes(documents.HISTORY.format(year=year))
        known = documents.calendar_days(calendar, date(year, 12, 31))
        if any(d not in known for d in scheduled if d.year == year):
            raise ValueError("Decision missing from the Federal Reserve calendar")
        publish(folder / f"calendar-{year}.html", calendar)
    for d in scheduled:
        url = documents.statement_url(d)
        row = direct_edition(url, str(d))
        raw = publisher_bytes(url)
        row["sha256"] = digest(raw)
        publish(folder / (row["sha256"] + ".pdf"), raw)
        records.append(row)
    publish(folder / "sources.json", json_bytes(records))


def predict(folder):
    study.forbid_outcomes(folder / "rates.csv", study.RATE_SNAPSHOT)
    rows = json.loads((folder / "sources.json").read_bytes())
    expected = sorted(
        {*dates("2017-19"), *dates("2020"), *map(date.fromisoformat, EMERGENCY)}
    )
    if [r["date"] for r in rows] != list(map(str, expected)):
        raise ValueError("Source schedule differs from frozen registration")
    for cohort in SCHEDULES:
        days = dates(cohort)
        target = {str(d) for d in days[:-1]}
        relevant = [
            r
            for r in rows
            if str(days[0] - timedelta(days=390)) <= r["date"] <= str(days[-2])
        ]
        forecasts = study.predict_rows(
            relevant, target, lambda r: (folder / (r["sha256"] + ".pdf")).read_bytes()
        )
        raw = json_bytes({"rule_sha256": study.rule_hash(), "rows": forecasts})
        publish(folder / f"{cohort}-predictions.json", raw)
        publish(folder / f"{cohort}.sha256", digest(raw).encode())


def grade(folder, cohort):
    study.offline()
    outcomes = (folder / "rates.csv").read_bytes()
    series = {
        date.fromisoformat(r["observation_date"]): Decimal(r["DFEDTARU"])
        for r in csv.DictReader(io.StringIO(outcomes.decode()))
        if r["DFEDTARU"] not in ("", ".")
    }
    raw = (folder / f"{cohort}-predictions.json").read_bytes()
    frame = json.loads(raw)
    schedule = dates(cohort)
    if (
        digest(raw) != (folder / f"{cohort}.sha256").read_text()
        or frame["rule_sha256"] != study.rule_hash()
        or [r["date"] for r in frame["rows"]] != [str(d) for d in schedule[:-1]]
    ):
        raise ValueError("Prediction seal, schedule or registered rule differs")

    def direction(a, b):
        return "higher" if b > a else "lower" if b < a else "within"

    rows = []
    for pred, current, after in zip(
        frame["rows"], schedule[:-1], schedule[1:], strict=True
    ):
        rate = series[current + timedelta(days=3)]
        rows.append(
            {
                **pred,
                "outcome_date": str(after),
                "actual": direction(rate, series[after + timedelta(days=3)]),
                "no_change": "within",
                "previous_action": direction(series[current - timedelta(days=2)], rate),
            }
        )

    def count(items):
        return {
            "n": len(items),
            **{
                k: sum(r[k] == r["actual"] for r in items)
                for k in ("reference", "no_change", "previous_action")
            },
        }

    return {
        "series": cohort,
        "predictions_sha256": digest(raw),
        "outcomes_sha256": digest(outcomes),
        "scores": count(rows),
        "transitions": count([r for r in rows if r["previous_action"] != r["actual"]]),
        "by_outcome": {
            d: count([r for r in rows if r["actual"] == d])
            for d in ("higher", "lower", "within")
        },
        "actionable": sum(bool(r.get("actionable")) for r in rows),
        "rows": rows,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("fetch", "predict", "fetch-outcomes", "grade"))
    p.add_argument("folder", type=Path)
    a = p.parse_args()
    a.folder.mkdir(exist_ok=True, parents=True)
    if a.action == "fetch":
        fetch(a.folder)
    elif a.action == "predict":
        predict(a.folder)
    elif a.action == "fetch-outcomes":
        if not all((a.folder / f"{cohort}.sha256").is_file() for cohort in SCHEDULES):
            raise ValueError("Seal both sets of predictions first")
        publish(a.folder / "rates.csv", study.public_bytes(outcome_url()))
    else:
        for cohort in SCHEDULES:
            publish(
                a.folder / f"{cohort}-grade.json", json_bytes(grade(a.folder, cohort))
            )


if __name__ == "__main__":
    main()
