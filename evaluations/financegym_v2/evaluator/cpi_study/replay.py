"""Operator-only replay of the pre-registered one-release-ahead US core CPI comparison."""

import argparse
import hashlib
import json
import random
import re
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
PROTOCOL = "843a0fd20c0b40c59c597927265ffef3c7e0d0f2ca6c4e5dbf26d2abf79e3e23"
SEALED = "28f3e3e4ecadbeb26d35dfa7773448dded5fbd2019a328259e31475536eea2de"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write(path, value):
    raw = (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()
    path.write_bytes(raw)
    return digest(raw)


def observed(material):
    """Separate the seven monthly changes in Table A from the trailing twelve-month rate."""
    ref = material["reference_month"]
    match = re.fullmatch(
        r"https://www\.bls\.gov/news\.release/archives/cpi_(\d{8})\.pdf",
        material["pdf"],
    )
    if not match or not re.fullmatch(r"20\d{2}-(?:0[1-9]|1[0-2])", ref):
        raise ValueError("Expected a dated BLS CPI release")
    date = datetime.strptime(match[1], "%m%d%Y")
    embargo = datetime.fromisoformat(material["embargo_utc"]).astimezone(
        ZoneInfo("America/New_York")
    )
    if (embargo.date(), embargo.hour, embargo.minute) != (date.date(), 8, 30):
        raise ValueError("Embargo timestamp disagrees with the publisher's release")
    numbers = material["table_a"]
    if len(numbers) != 8 or not all(re.fullmatch(r"-?\d*\.\d", v) for v in numbers):
        raise ValueError("Invalid Table A row")
    values = [int(10 * Decimal(v)) for v in numbers]
    return {
        "reference_month": ref,
        "published_utc": material["embargo_utc"],
        "pdf_url": material["pdf"],
        "html_url": material["pdf"].replace(".pdf", ".htm"),
        "pdf_sha256": material["sha256"],
        "monthly_rates_tenths": values[:7],
        "yearly_rate_tenths": values[7],
    }


def seal(path):
    raw = (HERE / "protocol.json").read_bytes()
    if digest(raw) != PROTOCOL:
        raise ValueError("Pre-registered protocol changed")
    protocol = json.loads(raw)
    eras = protocol["periods_by_anchor_reference_year"]
    expected = {
        f"{year}-{month:02}"
        for start, end in eras
        for year in range(start, end + 1)
        for month in protocol["anchor_reference_months"]
    }
    rows = []
    for entry in json.loads((HERE / "anchors.json").read_bytes()):
        source = observed(entry)
        period = source["reference_month"]
        year, month = map(int, period.split("-"))
        if period not in expected:
            raise ValueError("Unexpected or repeated anchor")
        expected.remove(period)
        era = next(f"{a}-{b}" for a, b in eras if a <= year <= b)
        series = source["monthly_rates_tenths"]
        rows.append(
            {
                "source": source,
                "target_month": f"{year}-{month + 1:02}",
                "latest": series[-1],
                "median": statistics.median(series),
                "era": era,
            }
        )
    if expected or {r["source"]["reference_month"] for r in rows} & {
        r["target_month"] for r in rows
    }:
        raise ValueError("Missing or overlapping forecast pair")
    if write(path, {"protocol_sha256": PROTOCOL, "predictions": rows}) != SEALED:
        raise ValueError(
            "Predictions differ from the file sealed before outcome retrieval"
        )


def sign(value):
    return (value > 0) - (value < 0)


def counts(rows):
    result = {"n": len(rows)}
    for arm in ("latest", "median"):
        hits = sum(
            sign(r[arm] - r["latest"]) == sign(r["actual"] - r["latest"]) for r in rows
        )
        mae = sum(abs(r[arm] - r["actual"]) for r in rows) / (10 * len(rows))
        result[arm] = {"correct": hits, "accuracy": hits / len(rows), "mae_pp": mae}
    return result


def summarize(rows):
    eras = defaultdict(list)
    for r in rows:
        eras[r["era"]].append(r)
    groups = {k: counts(v) for k, v in eras.items()}
    scores = counts(rows)
    clusters = {
        k: {
            year: [r for r in g if r["target_month"][:4] == year]
            for year in sorted({r["target_month"][:4] for r in g})
        }
        for k, g in eras.items()
    }
    diffs, errors = [], []
    rng = random.Random(2419)
    for _ in range(10000):
        sample = [
            r
            for c in clusters.values()
            for year in rng.choices(sorted(c), k=len(c))
            for r in c[year]
        ]
        s = counts(sample)
        diffs.append(s["median"]["accuracy"] - s["latest"]["accuracy"])
        errors.append(s["latest"]["mae_pp"] - s["median"]["mae_pp"])

    def limits(v):
        v.sort()
        return [round(v[249], 6), round(v[9749], 6)]

    limits_acc, limits_err = limits(diffs), limits(errors)
    return {
        "overall": scores,
        "eras": groups,
        "median_minus_control_accuracy_interval": limits_acc,
        "control_minus_median_mae_pp_interval": limits_err,
        "passes_registered_rule": bool(
            limits_acc[0] > 0
            and scores["median"]["mae_pp"] < scores["latest"]["mae_pp"]
            and all(
                g["median"]["accuracy"] >= g["latest"]["accuracy"]
                and g["median"]["mae_pp"] <= g["latest"]["mae_pp"]
                for g in groups.values()
            )
        ),
    }


def grade(sealed, output):
    raw = sealed.read_bytes()
    if digest(raw) != SEALED:
        raise ValueError("Unsealed predictions")
    preds = json.loads(raw)["predictions"]
    inputs = {
        r["reference_month"]: r
        for r in json.loads((HERE / "anchors.json").read_bytes())
    }
    outputs = {
        r["reference_month"]: r
        for r in json.loads((HERE / "outcomes.json").read_bytes())
    }
    if set(outputs) != {r["target_month"] for r in preds} or len(preds) != len(outputs):
        raise ValueError("Wrong target set")
    checked, strict, exclusions = [], [], []
    for pred in preds:
        anchor = inputs[pred["source"]["reference_month"]]
        target = outputs[pred["target_month"]]
        actual = observed(target)
        if actual["published_utc"] <= pred["source"]["published_utc"]:
            raise ValueError("Target had already been published")
        row = {**pred, "actual": actual["monthly_rates_tenths"][-1]}
        checked.append(row)
        uncertain = []
        for role, edition in [("anchor", anchor), ("target", target)]:
            latest = max(edition["created_utc"], edition["modified_utc"])
            if latest > edition["embargo_utc"]:
                uncertain.append(
                    {
                        "role": role,
                        "reference_month": edition["reference_month"],
                        "pdf_timestamp": latest,
                        "embargo": edition["embargo_utc"],
                    }
                )
        if uncertain:
            exclusions.append({"target": pred["target_month"], "reasons": uncertain})
        else:
            strict.append(row)
    releases = [*inputs.values(), *outputs.values()]
    report = {
        "protocol_sha256": PROTOCOL,
        "sealed_predictions_sha256": SEALED,
        "source_manifest_sha256": {
            n: digest((HERE / n).read_bytes())
            for n in ("anchors.json", "outcomes.json")
        },
        "all_registered_pairs": summarize(checked),
        "strict_edition_sensitivity": summarize(strict),
        "excluded_from_strict_sensitivity": exclusions,
        "pdf_crosschecks": {
            key: dict(Counter(r[key] for r in releases))
            for key in (
                "pdf_entire_table_row_crosscheck",
                "pdf_monthly_prose_crosscheck",
            )
        },
    }
    write(output, report)


def verify_pdfs(cache, fetch):
    from pypdf import PdfReader

    n = 0
    for role in ("anchors", "outcomes"):
        for r in json.loads((HERE / (role + ".json")).read_bytes()):
            observed(r)
            path = cache / role / (r["reference_month"] + ".pdf")
            if not path.exists() and fetch:
                req = Request(
                    r["pdf"],
                    headers={
                        "Accept": "application/pdf",
                        "Accept-Encoding": "identity",
                        "User-Agent": "ThesisTape public research / source verification",
                    },
                )
                with urlopen(req, timeout=25) as response:
                    data = response.read(4_000_001)
                if len(data) > 4_000_000 or digest(data) != r["sha256"]:
                    raise ValueError("Publisher bytes differ from the stored vintage")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            if digest(path.read_bytes()) != r["sha256"]:
                raise ValueError(f"Changed original PDF: {r['reference_month']}")
            metadata = PdfReader(path).metadata
            for timestamp, field in [
                (metadata.creation_date, "created_utc"),
                (metadata.modification_date, "modified_utc"),
            ]:
                if (
                    not timestamp
                    or not timestamp.tzinfo
                    or timestamp.astimezone(ZoneInfo("UTC")).isoformat() != r[field]
                ):
                    raise ValueError(f"Changed PDF metadata: {r['reference_month']}")
            n += 1
    print(f"Verified {n} PDF files and their recorded timestamps")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    subs = p.add_subparsers(dest="action", required=True)
    subs.add_parser("seal").add_argument("output", type=Path)
    g = subs.add_parser("grade")
    g.add_argument("sealed", type=Path)
    g.add_argument("output", type=Path)
    v = subs.add_parser("verify-pdfs")
    v.add_argument("cache", type=Path)
    v.add_argument("--fetch", action="store_true")
    args = p.parse_args()
    if args.action == "seal":
        seal(args.output)
    elif args.action == "grade":
        grade(args.sealed, args.output)
    else:
        verify_pdfs(args.cache, args.fetch)
