"""Reproduce retrieval on six issuers and check the selected facts in their original 10-Qs."""

import argparse
import hashlib
import json
import re
import time
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree

from scripts.research_desk_agent import Search
from scripts.sol_baseline import json_bytes

from ..evidence import publisher_bytes, select
from ..gateway import PublicGateway
from ..workflow import Task

ISSUERS = (
    (
        "apple",
        "Apple",
        "Q1 FY2024",
        "2024-02-05",
        "2024-02-02",
        "320193/000032019324000006/aapl-20231230.htm",
    ),
    (
        "microsoft",
        "Microsoft",
        "Q3 FY2024",
        "2024-04-29",
        "2024-04-25",
        "789019/000095017024048288/msft-20240331.htm",
    ),
    (
        "nvidia",
        "NVIDIA",
        "Q2 FY2025",
        "2024-09-05",
        "2024-08-28",
        "1045810/000104581024000264/nvda-20240728.htm",
    ),
    (
        "costco",
        "Costco Wholesale",
        "Q3 FY2024",
        "2024-06-10",
        "2024-06-06",
        "909832/000090983224000029/cost-20240512.htm",
    ),
    (
        "walmart",
        "Walmart",
        "Q1 FY2025",
        "2024-06-10",
        "2024-06-07",
        "104169/000010416924000105/wmt-20240430.htm",
    ),
    (
        "home-depot",
        "The Home Depot",
        "Q2 FY2024",
        "2024-08-27",
        "2024-08-20",
        "354950/000035495024000201/hd-20240728.htm",
    ),
)
CONCEPTS = {"Assets": "USD", "EarningsPerShareDiluted": "USD/shares"}


def original_facts(raw, cik, label):
    # Some SEC responses wrap the original XHTML in browser analytics scripts.
    # Keep the transport hash over the original bytes, parse only the filing content.
    doc = ElementTree.fromstring(
        re.sub(rb"(?is)<script\b[^>]*>.*?</script\s*>", b"", raw)
    )

    def text(node):
        return " ".join("".join(node.itertext()).split())

    dei = {n.get("name"): text(n) for n in doc.findall(".//{*}nonNumeric")}
    if (
        dei["dei:DocumentType"] != "10-Q"
        or int(dei["dei:EntityCentralIndexKey"]) != int(cik)
        or label
        != dei["dei:DocumentFiscalPeriodFocus"]
        + " FY"
        + dei["dei:DocumentFiscalYearFocus"]
    ):
        raise ValueError(
            "Original report does not match the registered issuer, form or fiscal period"
        )
    end = datetime.strptime(dei["dei:DocumentPeriodEndDate"], "%B %d, %Y").date()
    contexts = {v.get("id"): v for v in doc.findall(".//{*}context")}
    units = {v.get("id"): v for v in doc.findall(".//{*}unit")}
    values = {k: set() for k in CONCEPTS}
    for node in doc.findall(".//{*}nonFraction"):
        concept = node.get("name", "").removeprefix("us-gaap:")
        if node.get("name") != "us-gaap:" + concept or concept not in values:
            continue
        ctx = contexts[node.get("contextRef")]
        if (
            ctx.find(".//{*}explicitMember") is not None
            or ctx.find(".//{*}typedMember") is not None
            or int(ctx.findtext(".//{*}identifier")) != int(cik)
        ):
            continue
        unit = units[node.get("unitRef")]
        if concept == "Assets":
            if (
                ctx.findtext(".//{*}instant") != str(end)
                or unit.findtext("{*}measure") != "iso4217:USD"
            ):
                continue
            start = None
        else:
            if (
                ctx.findtext(".//{*}endDate") != str(end)
                or unit.findtext(".//{*}unitNumerator/{*}measure") != "iso4217:USD"
                or unit.findtext(".//{*}unitDenominator/{*}measure") != "xbrli:shares"
            ):
                continue
            start = ctx.findtext(".//{*}startDate")
            if not start or not 61 <= 1 + (end - date.fromisoformat(start)).days <= 121:
                continue
        value = Decimal(node.get("sign", "") + text(node).replace(",", "")).scaleb(
            int(node.get("scale", "0"))
        )
        values[concept].add((format(value, "f"), start))
    if any(len(v) != 1 for v in values.values()):
        raise ValueError("Missing or conflicting consolidated fact in source filing")
    return str(end), {k: v.pop() for k, v in values.items()}


def hits(packet, facts, end, filed, cutoff, cik, accession):
    found = []
    for concept, (value, start) in facts.items():
        period = f"period {start} to {end}" if start else f"as of {end}"
        num = re.compile(
            rf"^{concept} = (-?[\d.]+) {CONCEPTS[concept]}; {period}\. SEC 10-Q filed {filed}\.$"
        )
        if any(
            (m := num.fullmatch(p["text"]))
            and Decimal(m[1]) == Decimal(value)
            and p["available"] == filed <= cutoff
            and f"/{cik}/{accession}/" in p["edition"]
            for p in packet
        ):
            found.append(concept)
    return sorted(found)


def verify(folder, fetch, baseline):
    def cached(path, url, limit, accept):
        if not path.exists() and fetch:
            time.sleep(0.2)
            raw = publisher_bytes(url, max_bytes=limit, accept=accept)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            path.with_suffix(".url").write_text(url)
        if path.with_suffix(".url").read_text() != url or path.stat().st_size > limit:
            raise ValueError("Original URL or size differs from cached response")
        return path.read_bytes()

    def http(url, *, max_bytes):
        key = hashlib.sha256(url.encode()).hexdigest()
        return cached(
            folder / "transport" / (key + ".json"), url, max_bytes, "application/json"
        )

    old = json.loads(baseline.read_bytes())
    results = []
    for case, issuer, label, cutoff, filed, source in ISSUERS:
        cik, accession, _ = source.split("/")
        question = f"What did {issuer} report for diluted earnings per share in {label} and total assets at the end of that quarter?"
        g = PublicGateway(Task(question, cutoff), folder, folder, http=http)
        pool = g._quarterly_filing(
            Search(query=question, titles=[issuer], filing_terms=""), cutoff
        )
        writer = [p.public() for p in select(pool, [question], cutoff).values()]
        url = "https://www.sec.gov/Archives/edgar/data/" + source
        raw = cached(
            folder / "original-documents" / (case + ".htm"),
            url,
            16_000_000,
            "text/html",
        )
        end, facts = original_facts(raw, cik, label)

        results.append(
            {
                "issuer": issuer,
                "case": case,
                "question": question,
                "cutoff": cutoff,
                "filed": filed,
                "original_url": url,
                "original_sha256": hashlib.sha256(raw).hexdigest(),
                "period_end": end,
                "facts": {
                    k: {"value": v, "unit": CONCEPTS[k], "start": s}
                    for k, (v, s) in facts.items()
                },
                "before": hits(old[case], facts, end, filed, cutoff, cik, accession),
                "after": hits(writer, facts, end, filed, cutoff, cik, accession),
            }
        )
    return {
        "baseline_commit": "19b1f24",
        "unit": "Requested, correct fact in writer evidence, verified against original inline XBRL",
        "requested": len(results) * 2,
        "before": sum(len(r["before"]) for r in results),
        "after": sum(len(r["after"]) for r in results),
        "companies": results,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cache", type=Path)
    cli.add_argument("--fetch", action="store_true")
    args = cli.parse_args()
    print(
        json_bytes(
            verify(
                args.cache,
                args.fetch,
                Path(__file__).with_name("filing-quarter-baseline.json"),
            )
        ).decode(),
        end="",
    )
