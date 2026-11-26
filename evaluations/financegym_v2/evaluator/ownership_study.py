"""Compare writer-visible Form 4 citations with the SEC's separately published quarterly transaction tables."""

import argparse
import csv
import json
import re
from datetime import datetime
from decimal import Decimal
from io import TextIOWrapper
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from scripts.focused_archive import facets
from scripts.research_desk_agent import Search
from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes

from ..evidence import digest, find_primary, publisher_bytes, select
from ..gateway import PublicGateway
from ..workflow import Task

CASES = Path(__file__).with_name("ownership-cases.json")
QUARTERS = (
    "https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/"
)


def fetch(case, folder, *, with_title=True):
    folder.mkdir(parents=True, exist_ok=True)
    task = Task(case["question"], case["cutoff"])
    gateway = PublicGateway(task, folder, folder)
    gateway.library = []
    job = Search(
        query=task.question,
        titles=[case["company"]] if with_title else [],
        filing_terms="Form 4",
    )
    pool = gateway([job], task.cutoff)
    first = select(pool, facets(task.question) or [task.question], task.cutoff)
    follow = find_primary(first, pool, task.question, task.cutoff)
    selected = dict.fromkeys([*first.values(), *follow.values()])
    publish(
        folder / "retrieval.json",
        json_bytes(
            {
                "question": task.question,
                "cutoff": task.cutoff,
                "selected": [p.public() for p in selected],
                "health": gateway.health,
            }
        ),
    )


def quarter(case):
    return case["start"][:4] + "q" + str((int(case["start"][5:7]) - 1) // 3 + 1)


def date(value):
    return datetime.strptime(value, "%d-%b-%Y").date().isoformat()


def reference(case, path):
    def rows(z, table):
        with z.open(table + ".tsv") as f:
            yield from csv.DictReader(
                TextIOWrapper(f, encoding="utf-8-sig"), delimiter="\t"
            )

    # Dates for the reference come from the quarterly TSV, independently of the live company index.
    # Eligible same-day filings can validate an excerpt. Exclude that day from the recall denominator
    # since the bulk table has no UTC acceptance time.
    with ZipFile(path) as z:
        filings = {
            r["ACCESSION_NUMBER"].replace("-", ""): date(r["FILING_DATE"])
            for r in rows(z, "SUBMISSION")
            if r["ISSUERTRADINGSYMBOL"].upper() == case["ticker"]
            and r["DOCUMENT_TYPE"] in ("4", "4/A")
            and case["start"] <= date(r["FILING_DATE"]) <= case["cutoff"]
        }
        persons = {}
        for r in rows(z, "REPORTINGOWNER"):
            key = r["ACCESSION_NUMBER"].replace("-", "")
            if key in filings:
                persons.setdefault(key, set()).add(r["RPTOWNERNAME"].casefold())
        out = {}
        for table, numeral in (("NONDERIV_TRANS", "I"), ("DERIV_TRANS", "II")):
            for r in rows(z, table):
                key = r["ACCESSION_NUMBER"].replace("-", "")
                if (
                    key in filings
                    and r["TRANS_DATE"]
                    and case["start"] <= date(r["TRANS_DATE"]) <= case["cutoff"]
                ):
                    out.setdefault(key, []).append((numeral, r))
    return filings, persons, out


def equal_number(value, raw, tolerance=Decimal(0)):
    if not raw or not value:
        return not raw and not value
    return abs(Decimal(value.replace(",", "")) - Decimal(raw)) <= tolerance


def same_label(first, second):
    return first.casefold().split() == second.casefold().split()


def originals(health, folder):
    found = {}
    for source in health:
        for witness in source.get("originals", []):
            sha = witness["sha256"]
            if not re.fullmatch("[0-9a-f]{64}", sha):
                raise ValueError("Invalid original filing digest")
            raw = (folder / ("sec-ownership-" + sha + ".xml")).read_bytes()
            if digest(raw) != sha:
                raise ValueError("Original filing bytes changed")
            found[witness["accession"].replace("-", "")] = (witness, ET.fromstring(raw))
    return found


def original_matches(p, witness, xml, qty, px, code):
    table = re.fullmatch(
        r"Table (I|II), (non-derivative|derivative) transaction ([1-9]\d*)",
        p["locator"],
    )
    if not table or not qty or not code or p["available"] != witness["available"]:
        return False
    url = urlsplit(p["url"])
    # Bind the cited rendering to the source accession, filename and issuer directory.
    canonical = re.sub(r"/xslF345X\d{2}/", "/", url.path)
    if (
        "https://www.sec.gov" + canonical != witness["raw_url"]
        or p["edition"] != p["url"]
    ):
        return False
    tag = {"I": "nonDerivative", "II": "derivative"}[table[1]]
    if (table[1] == "I") != (table[2] == "non-derivative"):
        return False
    rows = xml.findall(f"{tag}Table/{tag}Transaction")
    index = int(table[3]) - 1
    if index >= len(rows):
        return False
    row = rows[index]
    return (
        row.findtext("transactionDate/value") in p["text"]
        and same_label(row.findtext("securityTitle/value", ""), qty[2])
        and row.findtext("transactionCoding/transactionCode") == code[1]
        and row.findtext("transactionAmounts/transactionAcquiredDisposedCode/value")
        == {"acquired": "A", "disposed": "D"}[qty[3]]
        and equal_number(
            qty[1], row.findtext("transactionAmounts/transactionShares/value")
        )
        and equal_number(
            px[1] if px else "",
            row.findtext("transactionAmounts/transactionPricePerShare/value"),
        )
    )


def grade(case, references, selected, source_files):
    filings, owners, rows = references
    named = {
        k
        for k, names in owners.items()
        if any(
            all(
                re.search(r"\b" + re.escape(word.casefold()) + r"\b", name)
                for word in case.get("owner_terms", [case["owner"]])
            )
            for name in names
        )
    }
    expected = {
        t + "/" + r["TRANS_CODE"]
        for k, entries in rows.items()
        if k in named and filings[k] < case["cutoff"]
        for t, r in entries
    }
    supported, unmatched, count, named_count = {}, [], 0, 0
    for p in selected:
        if p["available"] > case["cutoff"]:
            raise ValueError("Post-cutoff evidence in the writer packet")
        url, body = urlsplit(p["url"]), p["text"]
        m = re.search(r"/Archives/edgar/data/\d+/(\d{18})/", url.path)
        if url.hostname != "www.sec.gov" or not m or m[1] not in rows:
            if p["kind"] == "sec_ownership":
                unmatched.append(p["url"])
            continue
        key = m[1]
        # Verify table, date, side, code, security, size and price together on the same TSV row.
        coded = re.search(r"\bCode ([A-Z])\b", body)
        qty = re.search(
            r"\b(\d[\d,.]*|\.\d+) units of (.+?) (acquired|disposed)\.", body
        )
        px = re.search(r"Reported price per unit: ([\d.]+)\.(?: |$)", body)
        if key not in source_files or not original_matches(
            p, *source_files[key], qty, px, coded
        ):
            if p["kind"] == "sec_ownership":
                unmatched.append(p["url"] + " " + p["locator"])
            continue
        hit = None
        for tab, r in rows[key]:
            if (
                coded
                and qty
                and p["locator"].startswith("Table " + tab + ",")
                and coded[1] == r["TRANS_CODE"]
                and date(r["TRANS_DATE"]) in body
                and same_label(qty[2], r["SECURITY_TITLE"])
                and qty[3]
                == {"A": "acquired", "D": "disposed"}.get(r["TRANS_ACQUIRED_DISP_CD"])
                # Some bulk fields are rounded to hundredths. Exact original values were checked above.
                and equal_number(qty[1], r["TRANS_SHARES"], Decimal("0.005"))
                and equal_number(
                    px[1] if px else "", r["TRANS_PRICEPERSHARE"], Decimal("0.005")
                )
                and all(n in body.casefold() for n in owners[key])
                and {"D": "Ownership: direct.", "I": "Ownership: indirect."}.get(
                    r["DIRECT_INDIRECT_OWNERSHIP"], ""
                )
                in body
            ):
                hit = tab + "/" + r["TRANS_CODE"]
                break
        if not hit:
            if p["kind"] == "sec_ownership":
                unmatched.append(p["url"] + " " + p["locator"])
            continue
        count += 1
        if key in named:
            named_count += 1
            supported.setdefault(
                hit,
                {"url": p["url"], "locator": p["locator"], "available": p["available"]},
            )
    return {
        "reporting_names_on_target_filings": sorted(
            set().union(*(owners[k] for k in named))
        ),
        "eligible_owner_categories": sorted(expected),
        "supported_owner_categories": supported,
        "categories_missing": sorted(expected - supported.keys()),
        "checked_rows": count,
        "checked_named_owner_rows": named_count,
        "unmatched_rows": unmatched,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["fetch", "references", "grade"])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--ticker")
    parser.add_argument(
        "--transfer",
        action="store_true",
        help="Use the later three questions without issuer-title hints",
    )
    parser.add_argument(
        "--before",
        type=Path,
        help="Optional comparison folder with old gateway outputs",
    )
    args = parser.parse_args()
    register = CASES.with_name("ownership-transfer.json") if args.transfer else CASES
    cases = [
        c
        for c in json.loads(register.read_bytes())
        if args.ticker in (None, c["ticker"])
    ]
    if not cases:
        parser.error("Unregistered issuer")
    folder = args.directory
    folder.mkdir(parents=True, exist_ok=True)
    results = {}
    for case in cases:
        ticker, q = case["ticker"], quarter(case)
        archive = folder / (q + ".zip")
        if args.action == "references":
            if not archive.exists():
                publish(
                    archive,
                    publisher_bytes(
                        QUARTERS + q + "_form345.zip",
                        accept="application/zip,application/octet-stream",
                    ),
                )
        elif args.action == "fetch":
            fetch(case, folder / "after" / ticker, with_title=not args.transfer)
        else:
            raw = (folder / "after" / ticker / "retrieval.json").read_bytes()
            receipt = json.loads(raw)
            if (receipt["question"], receipt["cutoff"]) != (
                case["question"],
                case["cutoff"],
            ):
                raise ValueError("Retrieval receipt belongs to another question")
            ref = reference(case, archive)
            result = {
                "quarter": q,
                "bulk_sha256": digest(archive.read_bytes()),
                "receipt_sha256": digest(raw),
                "after": grade(
                    case,
                    ref,
                    receipt["selected"],
                    originals(receipt["health"], folder / "after" / ticker),
                ),
            }
            if args.before:
                old_folder = args.before / ticker
                prior = old_folder / "retrieval.json"
                old = (
                    prior if prior.exists() else old_folder / "baseline.json"
                ).read_bytes()
                prior_result = json.loads(old)
                if prior.exists() and (
                    prior_result["question"],
                    prior_result["cutoff"],
                ) != (case["question"], case["cutoff"]):
                    raise ValueError("Baseline used a different assignment")
                previous = prior_result["selected"]
                # The prior gateway used its own prose format. Look for any link to an eligible
                # accession, including one embedded in an archive URL, without requiring our row format.
                links = {
                    p["url"]
                    for p in previous
                    if any(
                        "/" + acc + "/" in p["url"]
                        and "sec.gov/Archives/edgar/" in p["url"]
                        for acc in ref[0]
                    )
                }
                result["before"] = {
                    "passages": len(previous),
                    "eligible_filing_links": sorted(links),
                    "receipt_sha256": digest(old),
                }
            results[ticker] = result
    if args.action == "grade":
        print(
            json_bytes(
                {
                    "cases_sha256": digest(register.read_bytes()),
                    "issuer_title_supplied": not args.transfer,
                    "cases": results,
                }
            ).decode(),
            end="",
        )


if __name__ == "__main__":
    main()
