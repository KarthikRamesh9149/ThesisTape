"""Narrow reader for dated Stats NZ retail trade and consumer price workbooks.

Only published changes from the latest column or row of the original quarter's
tables are admissible. Never backfill old figures from a revised series.
"""

import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from decimal import Decimal
from http.client import HTTPException
from io import BytesIO
from urllib.error import URLError
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo

from scripts.disney_hulu_case import CaseError, read_saved_file
from scripts.run_checkpoint import publish

from .evidence import Passage, clean, day, digest

RETAIL = "Retail-trade-survey"
CPI = "Consumers-price-index"
KIND = "stats_nz_quarterly"
LIMIT = 3_000_000


def series(question):
    if not re.search(r"\b(?:new zealand|rbnz|stats nz|nz)\b", question, re.IGNORECASE):
        return []
    out = []
    if re.search(
        r"\b(?:retail (?:trade|sales)|(?:household|consumer) (?:demand|consumption|spending))\b",
        question,
        re.IGNORECASE,
    ):
        out.append(RETAIL)
    if re.search(r"\b(?:inflation|consumer prices?|cpi)\b", question, re.IGNORECASE):
        out.append(CPI)
    return out


def periods(end):
    """Probe at most two completed quarters, most recent first."""
    for _ in range(2):
        end = date(end.year, 1 + 3 * ((end.month - 1) // 3), 1) - timedelta(days=1)
        yield end


def urls(name, period):
    slug = f"{name}-{period:%B-%Y}-quarter"
    base = f"https://www.stats.govt.nz/assets/Uploads/{name}/{slug}/Download-data/"
    return [base + suffix + ".xlsx" for suffix in (slug.lower(), slug)]


def _require(ok):
    if not ok:
        raise ValueError("Unverified Stats NZ edition or table")


def _xml(book, path):
    with book.open(path) as f:
        raw = f.read(1_200_001)
    _require(len(raw) <= 1_200_000 and b"\x00" not in raw and b"<!" not in raw)
    return ET.fromstring(raw)


def _sheets(book, labels):
    # Resolve the named worksheets through the workbook, without evaluating
    # formulas, following external relationships or extracting files to disk.
    paths = {}
    for link in _xml(book, "xl/_rels/workbook.xml.rels"):
        key = link.get("Id")
        _require(key not in paths)
        paths[key] = link.get("Target")
    strings = [clean("".join(e.itertext())) for e in _xml(book, "xl/sharedStrings.xml")]
    result = {}
    for entry in _xml(book, "xl/workbook.xml").findall(".//{*}sheet"):
        name = entry.get("name")
        if name not in labels:
            continue
        key = entry.get(
            "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        )
        target = paths[key]
        _require(
            name not in result and re.fullmatch(r"worksheets/sheet\d+\.xml", target)
        )
        cells = result[name] = {}
        seen = set()
        for cell in _xml(book, "xl/" + target).findall(".//{*}c"):
            location = cell.get("r")
            _require(location and location not in seen)
            seen.add(location)
            value = cell.findtext("{*}v")
            if not value:
                continue
            if cell.find("{*}f") is not None:
                continue
            if cell.get("t") == "s":
                _require(value.isdigit())
                cells[location] = strings[int(value)]
            elif cell.get("t", "n") == "n" and re.fullmatch(
                r"-?\d{1,9}(?:\.\d{1,20})?", value
            ):
                cells[location] = Decimal(value)
    _require(set(result) == set(labels))
    return result


def _change(number):
    _require(isinstance(number, Decimal) and -100 <= number < 1000)
    # Accept only an exact displayed tenth plus spreadsheet floating-point noise.
    shown = number.quantize(Decimal(".1"))
    _require(abs(number - shown) < Decimal("1e-10"))
    return f"{shown}%"


def _prices(sheet, period):
    _require(
        sheet["A1"] == "Table 1"
        and sheet["A3"] == "Consumers price index"
        and sheet["O7"] == "All groups"
        and sheet["Q8"] == "Percentage change"
        and sheet["Q9"] == "From previous quarter"
        and sheet["S9"] == "From same quarter of previous year"
        and sheet["B45"] == period.strftime("%b")
        and str(sheet["A" + str(46 - period.month // 3)]) == str(period.year)
    )
    return (
        "Table 1 Q45 and S45",
        (
            f"All groups CPI. Percentage change from previous quarter {_change(sheet['Q45'])}. "
            f"From same quarter of previous year {_change(sheet['S45'])}."
        ),
    )


def _retail(tables, period):
    # The most recent quarter is column U. The year label sits over March,
    # two columns earlier for each subsequent quarter in the same year.
    year_cell = {3: "U6", 6: "S6", 9: "Q6", 12: "O6"}[period.month]
    for name, code, header in (
        ("Table 3", "SF91CS", "Seasonally adjusted retail sales values"),
        ("Table 4", "SF91KS", "Seasonally adjusted sales volumes (expressed in "),
    ):
        s = tables[name]
        _require(
            s["A1"] == name
            and s["A3"].startswith(header)
            and s["D26"] == code
            and s["A46"] == "All industries total"
            and s["A28"].startswith("Percentage change from previous quarter(")
            and s["U7"] == period.strftime("%b")
            and str(s[year_cell]) == str(period.year)
        )
    return (
        "Tables 3 and 4 U46",
        (
            "Seasonally adjusted retail sales, all industries total. "
            f"Percentage change from previous quarter. Retail sales volumes {_change(tables['Table 4']['U46'])}. "
            f"Sales values {_change(tables['Table 3']['U46'])}."
        ),
    )


def extract(raw, name, period, url, end):
    _require(
        name in (CPI, RETAIL)
        and period in periods(end)
        and url in urls(name, period)
        and len(raw) <= LIMIT
        and raw.startswith(b"PK\x03\x04")
    )
    title = f"{name.replace('-', ' ')}: {period:%B %Y} quarter"
    try:
        with ZipFile(BytesIO(raw)) as book:
            _require(
                len(book.namelist()) == len(set(book.namelist())) <= 300
                and sum(m.file_size for m in book.infolist()) <= 9_000_000
            )
            (modified,) = _xml(book, "docProps/core.xml").findall("{*}modified")
            stamp = datetime.fromisoformat(modified.text)
            _require(stamp.tzinfo is not None)
            tables = _sheets(
                book,
                ("Contents", "1")
                if name == CPI
                else ("Contents", "Table 3", "Table 4"),
            )
            cover = tables["Contents"]
            (row,) = [
                int(k[1:])
                for k, v in cover.items()
                if v == "Published by Stats NZ" and k.startswith("A")
            ]
            issued = datetime.strptime(cover[f"A{row + 1}"], "%d %B %Y").date()
            _require(
                cover["A1"] == title
                and cover[f"A{row + 2}"] == "www.stats.govt.nz"
                and period < issued <= min(end, period + timedelta(days=92))
                and stamp.astimezone(ZoneInfo("Pacific/Auckland")).date() <= issued
            )
            locator, details = (
                _prices(tables["1"], period) if name == CPI else _retail(tables, period)
            )
    except (
        BadZipFile,
        ET.ParseError,
        RuntimeError,
        KeyError,
        IndexError,
        AttributeError,
        TypeError,
        OverflowError,
    ) as exc:
        raise ValueError("Malformed quarterly edition") from exc
    return Passage(
        title,
        url,
        url,
        "Stats NZ",
        issued.isoformat(),
        KIND,
        locator,
        f"New Zealand. {title}. Table extract. {details} Published by Stats NZ {issued.day} {issued:%B %Y}.",
    )


def search(question, cutoff, folder, fetch):
    out, proofs = [], []
    for name in series(question):
        for period in periods(day(cutoff)):
            for url in urls(name, period):
                try:
                    raw = fetch(url, max_bytes=LIMIT)
                    row = extract(raw, name, period, url, day(cutoff))
                except (OSError, HTTPException, ValueError) as exc:
                    status = getattr(exc, "code", None)
                    if status in {403, 429} or (
                        status is None
                        and isinstance(exc, (URLError, TimeoutError, ConnectionError))
                    ):
                        return out, {
                            "source": KIND,
                            "editions": proofs,
                            "unavailable": status or "transport",
                        }
                    continue
                sha = digest(raw)
                publish(folder / f"stats-nz-{sha}.xlsx", raw)
                out.append(row)
                proofs.append(
                    {
                        "series": name,
                        "period": period.isoformat(),
                        "url": url,
                        "sha256": sha,
                    }
                )
                break
            else:
                continue
            break
    return out, {"source": KIND, "editions": proofs}


def verify(passages, health, cutoff, folder, question):
    rows = [p for p in passages if p.kind == KIND]
    try:
        proofs = [
            p for item in health if item.get("source") == KIND for p in item["editions"]
        ]
        if not rows and not proofs:
            return
        _require(folder is not None and question and len(proofs) == len(rows) <= 2)
        _require(len({p["series"] for p in proofs}) == len(proofs))
        for row, proof in zip(rows, proofs, strict=True):
            sha = proof["sha256"]
            _require(
                proof["series"] in series(question)
                and re.fullmatch("[a-f0-9]{64}", sha)
            )
            raw = read_saved_file(folder / f"stats-nz-{sha}.xlsx")
            _require(
                digest(raw) == sha
                and row
                == extract(
                    raw,
                    proof["series"],
                    day(proof["period"]),
                    proof["url"],
                    day(cutoff),
                )
            )
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise CaseError("Changed Stats NZ evidence") from exc
