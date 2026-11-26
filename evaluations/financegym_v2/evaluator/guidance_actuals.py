"""Cross-check release headlines against the original consolidated 10-Q/K sales figures."""

import argparse
import json
import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree

from scripts.sol_baseline import json_bytes

from ..evidence import digest
from ..filing_quarters import ACCESSION, report_periods
from .guidance_filings import LEAF, url_base
from .guidance_sources import transport
from .guidance_study import DATA, ISSUERS

CONTRACT_SALES = "RevenueFromContractWithCustomerExcludingAssessedTax"
SALES = {
    "Amazon": (CONTRACT_SALES,),
    "NVIDIA": ("Revenues", CONTRACT_SALES),
    "Salesforce": (CONTRACT_SALES,),
}


def statements(issuer, get):
    cik = ISSUERS[issuer]
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json"
    company = json.loads(get(url, max_bytes=50_000_000))
    if str(company["cik"]).lstrip("0") != cik:
        raise ValueError("Company Facts returned another issuer")
    facts = (
        f | {"tag": tag}
        for tag in SALES[issuer]
        for f in company["facts"]["us-gaap"][tag]["units"]["USD"]
    )
    groups = defaultdict(list)
    for f in facts:
        if (
            f.get("fy") in range(2021, 2026)
            and (f.get("form"), f.get("fp"))
            in {("10-Q", "Q1"), ("10-Q", "Q2"), ("10-Q", "Q3"), ("10-K", "FY")}
            and ACCESSION.fullmatch(f["accn"])
            and f.get("start")
            and f["start"] <= f["end"] <= f["filed"]
            and type(f["val"]) is int
        ):
            groups[(f["accn"], f["filed"], f["form"])].append(f)
    indexed = report_periods(get, cik, set(groups))
    periods = {}
    for key in sorted(groups, key=lambda k: (k[1], k[0])):
        if key not in indexed:
            raise ValueError(
                "Original periodic filing missing from the submissions index"
            )
        quarter_start, end, primary = indexed[key]
        acc, filed, form = key
        if not primary or not LEAF.fullmatch(primary):
            raise ValueError("Invalid periodic filing document")
        cells = [f for f in groups[key] if f["end"] == end]
        if not cells or len({(f["fy"], f["fp"]) for f in cells}) != 1:
            raise ValueError("Missing or ambiguous current financial statement")
        fy, fp = cells[0]["fy"], cells[0]["fp"]
        period = f"FY{fy}{'Q4' if fp == 'FY' else fp}"
        if period in periods:
            continue
        values = defaultdict(set)
        tags = {}
        for f in cells:
            values[f["start"]].add(f["val"])
            tags.setdefault(f["start"], f["tag"])
        if any(len(v) != 1 for v in values.values()):
            raise ValueError("Conflicting consolidated revenue for the same duration")
        periods[period] = {
            "form": form,
            "accession": acc,
            "filed": filed,
            "url": url_base({"cik": cik, "accession": acc}) + primary,
            "tags": tags,
            "end": end,
            "quarter_start": quarter_start,
            "values": {s: v.pop() for s, v in values.items()},
        }
    return periods


def operand(report, start):
    return {k: report[k] for k in ("url", "accession", "form", "filed", "end")} | {
        "tag": report["tags"][start],
        "start": start,
        "usd": report["values"][start],
    }


def confirm_revenue_line(source, get):
    """Verify equivalent line labels on original income statements when XBRL tags change."""
    raw = get(source["url"], max_bytes=16_000_000)
    if re.search(rb"<!ENTITY\s", raw, re.IGNORECASE):
        raise ValueError("Unexpected inline filing entity declaration")
    root = ElementTree.fromstring(
        re.sub(rb"(?is)<script\b[^>]*>.*?</script\s*>", b"", raw)
    )
    contexts = {
        c.get("id")
        for c in root.findall(".//{*}context")
        if c.findtext("./{*}period/{*}startDate") == source["start"]
        and c.findtext("./{*}period/{*}endDate") == source["end"]
        and c.find("./{*}entity/{*}segment") is None
        and c.find("./{*}scenario") is None
    }
    dollars = {
        u.get("id")
        for u in root.findall(".//{*}unit")
        if u.findtext("./{*}measure") == "iso4217:USD"
    }
    for table in root.findall(".//{*}table"):
        labels = " ".join(table.itertext()).lower()
        if "cost of revenue" not in labels or "net income" not in labels:
            continue
        for row in table.findall(".//{*}tr"):
            label = row.find("./{*}td")
            if label is None or "".join(label.itertext()).strip().lower() != "revenue":
                continue
            for cell in row.findall(".//{*}nonFraction"):
                if (
                    cell.get("name") == "us-gaap:" + source["tag"]
                    and cell.get("contextRef") in contexts
                    and cell.get("unitRef") in dollars
                    and not cell.get("sign")
                    and Decimal(
                        "".join(cell.itertext()).replace(",", "").strip()
                    ).scaleb(int(cell.get("scale", "0")))
                    == source["usd"]
                ):
                    return digest(raw)
    raise ValueError(
        "Cannot match the dollar amount on the consolidated revenue line of the original filing"
    )


def original_quarter(periods, period, get):
    report = periods[period]
    start = report["quarter_start"]
    if not start:
        raise ValueError("The SEC index did not establish the standalone quarter start")
    if start in report["values"]:
        source = operand(report, start)
        return source["usd"], [source]
    if not period.endswith("Q4"):
        raise ValueError("The original 10-Q lacks a stand-alone quarter value")
    nine = periods[period[:-1] + "3"]
    if date.fromisoformat(nine["end"]) + timedelta(days=1) != date.fromisoformat(start):
        raise ValueError("Nine months and fourth quarter do not meet")
    year_starts = [
        d
        for d in report["values"]
        if 350
        <= (date.fromisoformat(report["end"]) - date.fromisoformat(d)).days + 1
        <= 380
    ]
    if len(year_starts) != 1 or year_starts[0] not in nine["values"]:
        raise ValueError("No common fiscal-year start for the 10-K and nine-month 10-Q")
    if nine["filed"] > report["filed"]:
        raise ValueError("Incompatible nine-month financial statement")
    year, year_to_date = (operand(r, year_starts[0]) for r in (report, nine))
    if year["tag"] != year_to_date["tag"]:
        for source in (year, year_to_date):
            source["income_statement_sha256"] = confirm_revenue_line(source, get)
    return year["usd"] - year_to_date["usd"], [year, year_to_date]


def audit(receipts, get):
    rows = []
    for issuer in ISSUERS:
        periods = statements(issuer, get)
        for r in [v for v in receipts if v["issuer"] == issuer]:
            period = r["period"]
            usd, sources = original_quarter(periods, period, get)
            if not periods[period]["end"] <= r["available"] or usd <= 0:
                raise ValueError(
                    "Release predates the reported period or has invalid revenue"
                )
            actual = Decimal(usd) / Decimal(1_000_000_000)
            headline = Decimal(r["actual_usd_bn"])
            half_unit = Decimal(1).scaleb(headline.as_tuple().exponent) / 2
            rows.append(
                {
                    "issuer": issuer,
                    "period": period,
                    "release_url": r["url"],
                    "release_usd_bn": str(headline),
                    "statement_usd_bn": str(actual),
                    "within_printed_precision": abs(actual - headline) <= half_unit,
                    "operation": "year_less_nine_months"
                    if len(sources) == 2
                    else "reported_quarter",
                    "operands": sources,
                }
            )
    return {
        "release_receipts_sha256": digest(json_bytes(receipts)),
        "cases": rows,
        "checked": len(rows),
        "matched": sum(r["within_printed_precision"] for r in rows),
        "model_calls": 0,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--live", action="store_true")
    args = cli.parse_args()
    if not args.live:
        from ..__main__ import offline

        offline()
    receipt = audit(
        json.loads((DATA / "releases.json").read_bytes()),
        transport(args.directory / "raw", args.live),
    )
    print(json_bytes(receipt).decode(), end="")
    raise SystemExit(int(receipt["matched"] != receipt["checked"]))
