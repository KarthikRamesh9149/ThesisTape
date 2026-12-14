"""Recover the operative EU duty schedule from the exact archived edition already found."""

import re
from html.parser import HTMLParser

from scripts.disney_hulu_case import CaseError, read_saved_file
from scripts.focused_archive import check_source
from scripts.run_checkpoint import publish

from .evidence import Passage, clean, digest

SOURCE = "EU duty schedule"
LOCATOR = "Official Journal · duty rates and TARIC codes"
TOPIC = re.compile(
    r"\b(?:tariffs?|duties|duty|countervailing|anti.dumping)\b", re.IGNORECASE
)
ARCHIVE = re.compile(
    r"https://web\.archive\.org/web/\d{14}id_/https://eur-lex\.europa\.eu/legal-content/EN/TXT/HTML/\?[^\s#]+"
)


class Schedules(HTMLParser):
    """Retain the outer cells, including all names in nested company lists."""

    def __init__(self):
        super().__init__()
        self.stack = []
        self.results = []

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.stack.append([])
        elif self.stack and tag == "tr":
            self.stack[-1].append([])
        elif self.stack and self.stack[-1] and tag in ("td", "th"):
            self.stack[-1][-1].append([])

    def handle_data(self, data):
        for table in self.stack:
            if table and table[-1] and data.strip():
                table[-1][-1].append(data)

    def handle_endtag(self, tag):
        if tag != "table" or not self.stack:
            return
        rows = self.stack.pop()
        if not 2 <= len(rows) <= 100:
            return
        cells = [[clean(" ".join(c)) for c in r] for r in rows]
        if (
            len(cells[0]) != 3
            or cells[0][0] != "Company"
            or not re.fullmatch(
                r"(?:Provisional |Definitive )?(?:countervailing|anti-dumping) duty(?: rate)?",
                cells[0][1],
                re.IGNORECASE,
            )
            or cells[0][2] != "TARIC additional code"
        ):
            return
        if not all(
            len(r) == 3
            and 1 <= len(r[0]) <= 730
            and re.fullmatch(r"\d{1,3}(?:[,.]\d+)?\s*%", r[1])
            and (
                re.fullmatch("[A-Z0-9]{4}", r[2])
                or not r[2]
                and r[0].endswith("(Annex)")
            )
            for r in cells[1:]
        ):
            return
        if len({r[2] for r in cells[1:]}) == len(cells) - 1:
            self.results.append(cells)


def extract(raw, source, cutoff):
    row = check_source(source, cutoff)
    proof = row["proof"]
    url = row["url"].partition("#:~:text=")[0]
    if (
        row["kind"] != "wayback"
        or not ARCHIVE.fullmatch(capture(proof))
        or digest(raw) != proof["original_sha256"]
    ):
        raise CaseError("Wrong duty publication or archive bytes")
    try:
        doc = Schedules()
        doc.feed(raw.decode("utf-8"))
        doc.close()
    except (UnicodeError, ValueError, AssertionError):
        return []
    if doc.stack or len(doc.results) != 1:
        return []
    heading, *rows = doc.results[0]
    return [
        Passage(
            row["title"],
            url,
            url,
            "eur-lex.europa.eu",
            row["available"],
            "wayback",
            LOCATOR,
            " | ".join(heading) + " | " + " | ".join(r).removesuffix(" | "),
        )
        for r in rows
    ]


def capture(proof):
    return (
        "https://web.archive.org/web/"
        + proof["capture"]
        + "id_/"
        + proof["original_url"]
    )


def collect(found, raw_by_url, cutoff, directory, seen, health):
    out = []
    for item in found["sources"]:
        if item["kind"] != "wayback":
            continue
        proof = item["proof"]
        key = capture(proof)
        if key not in raw_by_url or key in seen or not ARCHIVE.fullmatch(key):
            continue
        seen.add(key)
        raw = raw_by_url[key]
        rows = extract(raw, item, cutoff)
        if not rows:
            continue
        path = directory / ("duty-" + digest(raw) + ".html")
        if not path.exists():
            publish(path, raw)
        if read_saved_file(path) != raw:
            raise CaseError("Changed duty publication")
        health.append({"source": SOURCE, "capture": item})
        out.extend(rows)
    return out


def verify(passages, health, cutoff, directory):
    expected = []
    for entry in health:
        if entry.get("source") != SOURCE:
            continue
        try:
            record = check_source(entry["capture"], cutoff)
            sha = record["proof"]["original_sha256"]
            if directory is None or not re.fullmatch(r"[0-9a-f]{64}", sha):
                raise CaseError("Missing duty table proof")
            raw = read_saved_file(directory / ("duty-" + sha + ".html"))
            rows = extract(raw, record, cutoff)
            if not rows:
                raise CaseError("Duty table missing from archived original")
            expected.extend(rows)
        except (KeyError, TypeError, ValueError, AttributeError, OSError) as exc:
            raise CaseError("Invalid archived duty schedule") from exc
    if [r for r in passages if r.locator == LOCATOR] != expected:
        raise CaseError("Duty schedule does not match the archived table")
