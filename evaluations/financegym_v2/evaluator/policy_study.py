"""Outcome-blind test of the policy reference used by the writer. No model calls."""

import argparse
import csv
import gzip
import io
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.request import Request, urlopen

from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes

from .. import policy_documents
from ..__main__ import offline
from ..evidence import digest, pdf_passages, publisher_bytes, select
from ..forecasting import policy_reference
from ..gateway import direct_edition

CALENDAR = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
RATES = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFEDTARU&cosd=2021-01-01&coed=2025-12-20"
DATES = "edf100f0117982d1e66f586babaae1d0523a01d45266d24ab8fdfc7a09239cf6"
RATE_SHA = "d7fc25489dbdc21c72d1461be083071f7b315f24af6ce19b7e9ba768a0c10043"
RATE_SNAPSHOT = Path(__file__).with_name("dfedtaru-2021-2025.csv.gz")
QUESTION = "What is the conditional direction of the federal funds target range at the next scheduled FOMC meeting relative to the current target?"
RULE_PATH = Path(__file__).resolve().parents[1] / "forecasting.py"


def lock_schedule(dates):
    if len(dates) != 40 or digest(json_bytes(dates)) != DATES:
        raise ValueError("Registered Federal Reserve meeting calendar changed")


def public_bytes(url):
    request = Request(
        url, headers={"User-Agent": "ThesisTape public research / source verification"}
    )
    try:
        with urlopen(request, timeout=12) as response:
            return response.read()
    except OSError:
        curl = shutil.which("curl")
        if not curl:
            raise
    return subprocess.run(
        [
            curl,
            "--fail",
            "--silent",
            "--show-error",
            "--location",
            "--connect-timeout",
            "6",
            "--max-time",
            "25",
            url,
        ],
        capture_output=True,
        check=True,
    ).stdout


def fetch(folder):
    calendar = folder / "calendar.html"
    if not calendar.exists():
        publish(calendar, public_bytes(CALENDAR))
    html = calendar.read_text()
    dates = sorted(
        {
            d
            for d in re.findall(
                r'<strong>Statement:</strong>\s*<br>\s*<a href="/monetarypolicy/files/monetary(20\d{6})a1\.pdf"',
                html,
                re.IGNORECASE,
            )
            if "2021" <= d[:4] <= "2025"
        }
    )
    lock_schedule(dates)
    rows = []
    for d in dates:
        day = date.fromisoformat(d).isoformat()
        row = direct_edition(
            "https://www.federalreserve.gov/monetarypolicy/files/monetary"
            + d
            + "a1.pdf",
            day,
        )
        raw = publisher_bytes(row["url"])
        row["sha256"] = digest(raw)
        # Preserve all scheduled assignments, including any edition rejected by historical checks.
        publish(folder / (row["sha256"] + ".pdf"), raw)
        rows.append(row)
    publish(folder / "sources.json", json_bytes(rows))


def rule_hash():
    return digest(
        RULE_PATH.read_bytes() + b"\0" + Path(policy_documents.__file__).read_bytes()
    )


def forbid_outcomes(*paths):
    offline()
    outcome_files = {Path(p).resolve() for p in paths}

    def deny_outcomes(event, args):
        if (
            event == "open"
            and isinstance(args[0], (str, bytes))
            and Path(os.fsdecode(args[0])).resolve() in outcome_files
        ):
            raise PermissionError("Later Fed outcomes are closed during prediction")

    sys.addaudithook(deny_outcomes)


def predict_rows(rows, targeted, read):
    """Advance in publication order. Only previously verified decision excerpts enter a forecast."""
    history = []
    predictions = []
    for row in rows:
        asof = row["date"]
        pred = {
            "date": asof,
            "sha256": row.get("sha256"),
            "url": row["url"],
            "reference": None,
        }
        try:
            raw = read(row)
            if digest(raw) != row.get("sha256") or direct_edition(row["url"], asof) != {
                k: v for k, v in row.items() if k != "sha256"
            }:
                raise ValueError("Fed statement identity or hash changed")
            original = pdf_passages(row, raw)
            if asof in targeted:
                visible = select(original, [QUESTION], asof)
                recent = policy_documents.excerpts(history, date.fromisoformat(asof))[
                    :7
                ]
                visible.update({f"H{i}": p for i, p in enumerate(recent, 1)})
                signal = policy_reference(QUESTION, asof, visible)
                if signal:
                    pred.update(signal)
                    pred["history_sources"] = {
                        f"H{i}": p.edition for i, p in enumerate(recent, 1)
                    }
                else:
                    pred["unavailable"] = "No eligible current decision passage"
            history.extend(
                policy_documents.excerpts(original, date.fromisoformat(asof))
            )
        except (ValueError, OSError) as exc:
            pred["unavailable"] = str(exc)
        if asof in targeted:
            predictions.append(pred)
    if [r["date"] for r in predictions] != sorted(targeted):
        raise ValueError("Incomplete or unordered policy series")
    return predictions


def predict(folder, output):
    forbid_outcomes(RATE_SNAPSHOT, folder / "rates.csv")
    rows = json.loads((folder / "sources.json").read_bytes())
    lock_schedule([r["date"].replace("-", "") for r in rows])
    predictions = predict_rows(
        rows[:-1],
        {r["date"] for r in rows[:-1]},
        lambda row: (folder / (row["sha256"] + ".pdf")).read_bytes(),
    )
    publish(
        output,
        json_bytes(
            {
                "rule_sha256": rule_hash(),
                "dates_sha256": DATES,
                "rows": predictions,
            }
        ),
    )


def grade(folder, predictions, output):
    offline()
    rates = (folder / "rates.csv").read_bytes()
    if digest(rates) != RATE_SHA:
        raise ValueError("Different FRED outcomes")
    series = {
        r["observation_date"]: Decimal(r["DFEDTARU"])
        for r in csv.DictReader(io.StringIO(rates.decode()))
        if r["DFEDTARU"] not in ("", ".")
    }
    raw = predictions.read_bytes()
    frame = json.loads(raw)
    schedule = [r["date"] for r in json.loads((folder / "sources.json").read_bytes())]
    lock_schedule([d.replace("-", "") for d in schedule])
    if (
        frame["rule_sha256"] != rule_hash()
        or [r["date"] for r in frame["rows"]] != schedule[:-1]
    ):
        raise ValueError("Incomplete forecast series or a different rule")

    def rate(day, offset):
        return series[(date.fromisoformat(day) + timedelta(days=offset)).isoformat()]

    def direction(a, b):
        return "higher" if b > a else "lower" if b < a else "within"

    rows = []
    for r, next_day in zip(frame["rows"], schedule[1:], strict=True):
        current = rate(r["date"], 3)
        actual = direction(current, rate(next_day, 3))
        last = direction(rate(r["date"], -2), current)
        rows.append(
            {
                "date": r["date"],
                "outcome_date": next_day,
                "actual": actual,
                "reference": r["reference"],
                "no_change": "within",
                "previous_action": last,
                "basis": r.get("basis", r.get("unavailable")),
                "source_url": r["url"],
                "source_sha256": r["sha256"],
                "decision_witness": r.get("last_action_witness"),
                "guidance_witness": r.get("guidance_witness"),
            }
        )
    counts = Counter(r["actual"] for r in rows)
    report = {
        k: {
            "correct": sum(r[k] == r["actual"] for r in rows),
            "by_actual": {
                c: sum(r[k] == c == r["actual"] for r in rows) for c in counts
            },
        }
        for k in ("reference", "no_change", "previous_action")
    }
    publish(
        output,
        json_bytes(
            {
                "sources": CALENDAR,
                "evaluator_series": RATES,
                "outcomes_sha256": RATE_SHA,
                "sealed_predictions_sha256": digest(raw),
                "rule_sha256": frame["rule_sha256"],
                "meetings": len(schedule),
                "forecasts": len(rows),
                "abstained": sum(r["reference"] is None for r in rows),
                "actual": counts,
                "scores": report,
                "rows": rows,
                "model_api_calls": 0,
            }
        ),
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "action",
        choices=("fetch", "predict", "grade", "fetch-outcomes", "restore-outcomes"),
    )
    p.add_argument("folder", type=Path)
    p.add_argument("--predictions", type=Path)
    p.add_argument("--output", type=Path)
    a = p.parse_args()
    a.folder.mkdir(parents=True, exist_ok=True)
    if a.action == "fetch":
        fetch(a.folder)
    elif a.action in {"fetch-outcomes", "restore-outcomes"}:
        if a.action == "restore-outcomes":
            offline()
            raw = gzip.decompress(RATE_SNAPSHOT.read_bytes())
        else:
            raw = public_bytes(RATES)
        if digest(raw) != RATE_SHA:
            raise ValueError("External outcome series changed")
        publish(a.folder / "rates.csv", raw)
    elif a.action == "predict" and a.output:
        predict(a.folder, a.output)
    elif a.action == "grade" and a.predictions and a.output:
        grade(a.folder, a.predictions, a.output)
    else:
        p.error("Specify --output and, for grading, --predictions.")


if __name__ == "__main__":
    main()
