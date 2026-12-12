"""Bounded EDGAR tender-offer discovery. Read parties' filings, never treat them as neutral."""

import json
import re
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from http.client import HTTPException

from scripts.disney_hulu_case import CaseError, read_saved_file
from scripts.edgar_exhibits import ExhibitProse
from scripts.focused_archive import anchored, passages
from scripts.run_checkpoint import publish
from scripts.temporal_web import blocks_of

from . import ownership
from .evidence import Passage, clean, day, digest

TOPIC = re.compile(
    r"\b(?:tender offers?|tender bids?|hostile|takeovers?|poison pill|rights plan|cash offer|unsolicited (?:bid|proposal)|bidder|bidding war|proxy fight|competing bids?)\b",
    re.IGNORECASE,
)
KIND = "sec_tender"
SOURCE = "SEC tender and solicitation filings"
FORMS = ("SC TO-T", "SC TO-T/A", "SC 14D9", "SC 14D9/A", "DFAN14A")
FIELDS = (
    "accessionNumber",
    "form",
    "filingDate",
    "acceptanceDateTime",
    "primaryDocument",
)


def identity(row, cutoff):
    cik, acc, form, filed, stamp, filename = row
    if not (
        re.fullmatch(r"[1-9]\d{0,9}", cik)
        and ownership.ACCESSION.fullmatch(acc)
        and form in FORMS
        and re.fullmatch(
            r"[a-zA-Z0-9][\w.-]{0,150}\.html?", filename, re.ASCII | re.IGNORECASE
        )
    ):
        raise ValueError("Unexpected tender filing metadata")
    timestamp = datetime.fromisoformat(stamp)
    if timestamp.tzinfo is None:
        raise ValueError("Unknown acceptance timezone")
    publication = max(day(filed), timestamp.astimezone(UTC).date())
    if (
        not day(cutoff) - timedelta(days=183)
        <= day(filed)
        <= publication
        <= day(cutoff)
    ):
        raise ValueError("Tender filing outside the review window")
    return ownership.ARCHIVES + cik + "/" + acc.replace(
        "-", ""
    ) + "/" + filename, publication.isoformat()


def latest(data, cik, cutoff):
    index = json.loads(data)
    if str(index["cik"]).lstrip("0") != cik:
        raise ValueError("Wrong SEC filing directory")
    recent = index["filings"]["recent"]
    per_form = {}
    for fields in zip(*(recent[k] for k in FIELDS), strict=True):
        acc, form, filed, stamp, _ = fields
        if form not in FORMS or filed > cutoff:
            continue
        row = [cik, *fields]
        try:
            identity(row, cutoff)
        except ValueError:
            continue
        # Read the original alongside the latest amendment, never infer unchanged terms.
        key = (datetime.fromisoformat(stamp), acc)
        if form not in per_form or key > per_form[form][0]:
            per_form[form] = key, row
    return [per_form[f][1] for f in FORMS if f in per_form]


def excerpts(raw, row, cutoff, question):
    url, available = identity(row, cutoff)
    _, _, form, _, _, filename = row
    header = raw[:1024].decode("ascii", "replace")
    if any(
        re.search(r"(?mi)^<" + tag + r">[ \t]*" + re.escape(value) + r"\s*$", header)
        is None
        for tag, value in [("TYPE", form), ("FILENAME", filename), ("SEQUENCE", "1")]
    ):
        raise ValueError("Tender document differs from SEC index")
    html = raw.decode("utf-8", "replace")
    if "</body>" not in html.casefold() or "</document>" not in html.casefold():
        raise ValueError("Incomplete SEC body")
    blocks = blocks_of(ExhibitProse(html).paragraphs)
    text = " ".join(blocks)
    if not re.search(
        r"SECURITIES AND EXCHANGE COMMISSION", text[:800], re.IGNORECASE
    ) or not TOPIC.search(text):
        return []
    # The current registry supplies a navigational ID only. Require a named party
    # in the contemporaneous document as well, excluding generic transaction nouns.
    names = re.findall(r"\b[A-Z][A-Za-z0-9-]{2,}\b", question)
    common = {
        "the",
        "sec",
        "how",
        "why",
        "usc",
        "will",
        "what",
        "which",
        "when",
        "given",
        "would",
        "does",
        "has",
        "can",
        "board",
        "cash",
        "offer",
        "inc",
        "company",
        "corporation",
        "takeover",
        "tender",
        "acquisition",
        "merger",
        "bid",
        "bidder",
        "share",
        "and",
        "its",
        "ceo",
        "this",
        "could",
        "did",
        "from",
    }
    if not any(
        t.casefold() not in common
        and re.search(r"\b" + re.escape(t) + r"\b", text, re.IGNORECASE)
        for t in names
    ):
        return []
    result = []
    query = "consideration tendered shares financing conditions expiration antitrust approval shareholder rights recommendation"
    for block in passages(blocks, query, question, limit=5):
        excerpt = clean(block)
        link = anchored({"url": url, "proof": {}}, excerpt)["url"]
        result.append(
            Passage(
                "SEC " + form + " · filing party's statement",
                link,
                url,
                "SEC EDGAR",
                available,
                KIND,
                form + " · " + row[1],
                excerpt,
            )
        )
    return result


FUNDING = re.compile(
    r"\b(?:funding|financ(?:ing|ed)|debt|borrow\w*|credit|commitments?|facilit(?:y|ies)|funds)\b",
    re.IGNORECASE,
)


class FilingLinks(HTMLParser):
    """Only (b) funding exhibits linked by the verified Schedule TO in its own accession."""

    def __init__(self):
        super().__init__()
        self.files = {}
        self.text = []
        self.href = None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href = dict(attrs).get("href")
            self.text = []

    def handle_data(self, data):
        if self.href:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag != "a" or not self.href:
            return
        filename, self.href = self.href, None
        if not re.fullmatch(
            r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,150}\.html?",
            filename,
            re.IGNORECASE | re.ASCII,
        ):
            return
        label = re.sub(r"\s+", "", "".join(self.text))
        match = re.fullmatch(r"\(b\)\((\d{1,2})\)\*?", label, re.IGNORECASE)
        if match:
            self.files.setdefault(filename, match[1])


def exhibits(body, row, question):
    if row[2] != "SC TO-T" or not FUNDING.search(question):
        return []
    links = FilingLinks()
    links.feed(body.decode("utf-8", "replace"))
    links.close()
    return list(links.files.items())[:2]


def funding_excerpts(raw, row, cutoff, attachment):
    name, number = attachment
    url, available = identity(row, cutoff)
    # The caller binds this filename and exhibit label to the archived parent.
    url = url.rsplit("/", 1)[0] + "/" + name
    header = raw[:1024].decode("ascii", "replace")
    expected = "EX-99.(B)(" + number + ")"
    for key, pattern in [
        ("TYPE", re.escape(expected)),
        ("FILENAME", re.escape(name)),
        ("SEQUENCE", r"(?:[2-9]|[1-9]\d+)"),
    ]:
        values = re.findall(r"(?m)^<" + key + r">[ \t]*([^\r\n]+)", header)
        if len(values) != 1 or not re.fullmatch(
            pattern, values[0].strip(), 0 if key == "FILENAME" else re.IGNORECASE
        ):
            raise ValueError("Funding exhibit differs from tender filing")
    html = raw.decode("utf-8", "replace")
    if "</body>" not in html.casefold() or "</document>" not in html.casefold():
        raise ValueError("Incomplete funding exhibit")
    paragraphs = ExhibitProse(html).paragraphs
    heading = clean(" ".join(paragraphs[:18]))
    if not re.search(r"\bcommitment letter\b", heading[:1300], re.IGNORECASE):
        return []
    # Keep the original title, the parties and the conditional nature of the undertaking.
    excerpt = heading[:620].rsplit(" ", 1)[0] if len(heading) > 620 else heading
    parts = [excerpt]
    for pattern in (
        r"\b(?:several,? but not joint|hereby commit|commitment to provide|commits? to (?:provide|fund))",
        r"\b(?:subject solely|conditions precedent|subject to the conditions|subject only)\b",
    ):
        for line in paragraphs:
            match = re.search(pattern, line, re.IGNORECASE)
            if match:
                left = max(0, line.rfind(" ", 0, max(0, match.start() - 250)) + 1)
                snippet = line[left : left + 1420]
                if left + len(snippet) < len(line):
                    snippet = snippet.rsplit(" ", 1)[0]
                parts.append(clean(snippet))
                break
    return [
        Passage(
            "SEC tender exhibit · conditional financing commitment",
            anchored({"url": url, "proof": {}}, text)["url"],
            url,
            "SEC EDGAR",
            available,
            KIND,
            expected + " · " + row[1],
            text,
        )
        for text in dict.fromkeys(parts)
        if text
    ]


def save_original(directory, body):
    sha = digest(body)
    path = directory / ("tender-" + sha + ".htm")
    if path.exists():
        if read_saved_file(path) != body:
            raise CaseError("Changed tender filing")
    else:
        publish(path, body)
    return sha


def search(cik, question, cutoff, http, html, directory):
    raw = http(ownership.SUBMISSIONS + f"CIK{int(cik):010d}.json", max_bytes=12_000_000)
    rows = latest(raw, cik, cutoff)
    result = []
    status = {
        "source": SOURCE,
        "index_sha256": digest(raw),
        "originals": [],
        "failures": {},
    }
    for row in rows:
        url, _ = identity(row, cutoff)
        try:
            body = html(url, max_bytes=4_000_000)
            found = excerpts(body, row, cutoff, question)
        except (OSError, HTTPException, ValueError) as exc:
            status["failures"][row[1]] = getattr(exc, "code", type(exc).__name__)
            continue
        if not found:
            continue
        sha = save_original(directory, body)
        status["originals"].append([row, sha])
        result.extend(found)
        for name, number in exhibits(body, row, question):
            try:
                child = html(url.rsplit("/", 1)[0] + "/" + name, max_bytes=4_000_000)
                more = funding_excerpts(child, row, cutoff, (name, number))
            except (OSError, HTTPException, ValueError) as exc:
                if isinstance(exc, CaseError):
                    raise
                status["failures"][row[1] + "/" + name] = getattr(
                    exc, "code", type(exc).__name__
                )
                continue
            if more:
                status.setdefault("exhibits", []).append(
                    [sha, name, number, save_original(directory, child)]
                )
                result.extend(more)
    return result, status


def verify(items, health, cutoff, directory, question):
    actual = [p for p in items if p.kind == KIND]
    expected = []
    for entry in health:
        if entry.get("source") != SOURCE:
            continue
        parents = {}
        for row, sha in entry["originals"]:
            if (
                directory is None
                or not question
                or not re.fullmatch(r"[0-9a-f]{64}", sha)
            ):
                raise CaseError("Missing tender filing proof")
            raw = read_saved_file(directory / ("tender-" + sha + ".htm"))
            if digest(raw) != sha:
                raise CaseError("Changed SEC tender original")
            expected.extend(excerpts(raw, row, cutoff, question))
            parents[sha] = row, exhibits(raw, row, question)
        for parent, name, number, sha in entry.get("exhibits", []):
            if (
                parent not in parents
                or (name, number) not in parents[parent][1]
                or not re.fullmatch(r"[0-9a-f]{64}", sha)
            ):
                raise CaseError("Unbound tender exhibit")
            child = read_saved_file(directory / ("tender-" + sha + ".htm"))
            if digest(child) != sha:
                raise CaseError("Changed tender exhibit")
            expected.extend(
                funding_excerpts(child, parents[parent][0], cutoff, (name, number))
            )
    if set(expected) != set(actual):
        raise CaseError("Tender citation differs from the saved filing")
