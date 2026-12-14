"""Replay the preregistered quarterly revenue comparison from dated SEC release receipts."""

import argparse
import json
from decimal import Decimal
from pathlib import Path
from statistics import mean

from scripts.sol_baseline import json_bytes

from ..evidence import digest

DATA = Path(__file__).with_name("revenue_guidance")
ISSUERS = {"Amazon": "1018724", "NVIDIA": "1045810", "Salesforce": "1108524"}
METHODS = ("last_quarter", "seasonal_growth", "issuer_midpoint")


def label(index):
    year, quarter = divmod(index, 4)
    return f"FY{year}Q{quarter + 1}"


def schedule():
    return [(issuer, q) for issuer in ISSUERS for q in range(2023 * 4, 2026 * 4)]


def prediction(issuer, target, history):
    """Only the three named fiscal periods may supply an input to the forecast."""
    periods = [label(target - n) for n in (1, 4, 5)]
    if any(p not in history or not history[p].get("actual_usd_bn") for p in periods):
        return {"missing": "A required earlier quarterly release is missing"}
    latest, seasonal, prior = (history[p] for p in periods)
    cutoff = latest["available"]
    if (
        any(
            r["issuer"] != issuer or r["period"] != p or r["available"] > cutoff
            for r, p in zip((latest, seasonal, prior), periods, strict=True)
        )
        or not prior["available"] < seasonal["available"] < cutoff
    ):
        raise ValueError(
            "Historical filing identity or order differs from the forecast"
        )
    guidance = latest["guidance"]
    if not guidance or guidance["target"] != label(target):
        return {"missing": "No eligible consolidated next-quarter guidance"}
    current, same_target, same_current = (
        Decimal(r["actual_usd_bn"]) for r in (latest, seasonal, prior)
    )
    low, high = (Decimal(guidance[k]) for k in ("low_usd_bn", "high_usd_bn"))
    if (
        not all(
            a.is_finite() and a > 0
            for a in (current, same_target, same_current, low, high)
        )
        or low > high
    ):
        raise ValueError("Invalid sales or guidance bounds")
    return {
        "cutoff": cutoff,
        "sources": [history[p]["url"] for p in periods],
        "latest_actual_usd_bn": str(current),
        "guidance_usd_bn": [str(low), str(high)],
        "estimates_usd_bn": {
            "last_quarter": str(current),
            "seasonal_growth": str(same_target * current / same_current),
            "issuer_midpoint": str((low + high) / 2),
        },
    }


def forecast(rows):
    by_key = {(r["issuer"], r["period"]): r for r in rows}
    if len(rows) != len(by_key):
        raise ValueError("Duplicate issuer and fiscal quarter")
    forecasts = []
    for issuer, q in schedule():
        allow = {label(q - n) for n in (1, 4, 5)}
        visible = {p: by_key[issuer, p] for p in allow if (issuer, p) in by_key}
        forecasts.append(
            {"issuer": issuer, "target": label(q), **prediction(issuer, q, visible)}
        )
    return forecasts


def direction(value, previous):
    return (value > previous) - (value < previous)


def summary(cases):
    matched = [r for r in cases if "absolute_percentage_error" in r]
    return {
        "enrolled": len(cases),
        "matched": len(matched),
        "inside_guidance": sum(r["inside_guidance"] for r in matched),
        "correct_sequential_directions": {
            m: sum(r["correct_sequential_direction"][m] for r in matched)
            for m in METHODS
        },
        "mean_absolute_percentage_error": {
            m: str(mean(Decimal(r["absolute_percentage_error"][m]) for r in matched))
            if matched
            else None
            for m in METHODS
        },
    }


def evaluate(forecasts, actuals):
    keys = [(issuer, label(q)) for issuer, q in schedule()]
    if [(f["issuer"], f["target"]) for f in forecasts] != keys:
        raise ValueError("Forecasts must include every registered slot in order")
    observed = {(r["issuer"], r["period"]): r for r in actuals}
    if len(observed) != len(actuals):
        raise ValueError("An outcome period was supplied twice")
    cases = []
    for f, key in zip(forecasts, keys, strict=True):
        r = observed.get(key)
        if "missing" in f or not r or not r.get("actual_usd_bn"):
            cases.append(
                {**f, "missing": f.get("missing", "Original outcome release missing")}
            )
            continue
        if r["available"] <= f["cutoff"] or r["url"] in f["sources"]:
            raise ValueError("The outcome release entered the forecast period")
        actual = Decimal(r["actual_usd_bn"])
        if not actual.is_finite() or actual <= 0:
            raise ValueError("Invalid observed revenue")
        previous = Decimal(f["latest_actual_usd_bn"])
        low, high = map(Decimal, f["guidance_usd_bn"])
        estimates = {k: Decimal(v) for k, v in f["estimates_usd_bn"].items()}
        cases.append(
            {
                **f,
                "outcome_available": r["available"],
                "outcome_url": r["url"],
                "actual_usd_bn": str(actual),
                "inside_guidance": low <= actual <= high,
                "absolute_percentage_error": {
                    m: str(abs(v - actual) / actual * 100) for m, v in estimates.items()
                },
                "correct_sequential_direction": {
                    m: direction(v, previous) == direction(actual, previous)
                    for m, v in estimates.items()
                },
            }
        )
    all_ = summary(cases)
    by_issuer = {
        issuer: summary([r for r in cases if r["issuer"] == issuer])
        for issuer in ISSUERS
    }

    def beats(s, m):
        errors = s["mean_absolute_percentage_error"]
        return s["matched"] > 0 and Decimal(errors["issuer_midpoint"]) < Decimal(
            errors[m]
        )

    directions = all_["correct_sequential_directions"]
    advance = (
        all_["matched"] >= 30
        and all(
            s["matched"] >= 9 and beats(s, "seasonal_growth")
            for s in by_issuer.values()
        )
        and all(beats(all_, m) for m in ("last_quarter", "seasonal_growth"))
        and directions["issuer_midpoint"] >= directions["seasonal_growth"]
    )
    return {
        "protocol_sha256": digest((DATA / "protocol.md").read_bytes()),
        "forecasts_sha256": digest(json_bytes(forecasts)),
        "passes_registered_rule": advance,
        "pooled": all_,
        "by_issuer": by_issuer,
        "cases": cases,
        "model_calls": 0,
        "scope": "Numeric company-wide quarterly revenue forecasts from three US issuers. Author-run evaluation using public earnings releases.",
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("forecast", "score"))
    p.add_argument("--receipts", type=Path, default=DATA / "releases.json")
    p.add_argument("--forecasts", type=Path, default=DATA / "forecasts.json")
    args = p.parse_args()
    from ..__main__ import offline

    offline()
    receipts = json.loads(args.receipts.read_bytes())
    result = (
        forecast(receipts)
        if args.action == "forecast"
        else evaluate(json.loads(args.forecasts.read_bytes()), receipts)
    )
    print(json_bytes(result).decode(), end="")
