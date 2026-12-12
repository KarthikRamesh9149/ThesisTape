"""Bounded EDGAR tender-offer discovery. Read parties' filings, never treat them as neutral."""

import json
import re
from datetime import UTC, datetime, timedelta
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
        sha = digest(body)
        path = directory / ("tender-" + sha + ".htm")
        if path.exists():
            if read_saved_file(path) != body:
                raise CaseError("Changed tender filing")
        else:
            publish(path, body)
        status["originals"].append([row, sha])
        result.extend(found)
    return result, status


def verify(items, health, cutoff, directory, question):
    actual = [p for p in items if p.kind == KIND]
    expected = []
    for entry in health:
        if entry.get("source") != SOURCE:
            continue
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
    if set(expected) != set(actual):
        raise CaseError("Tender citation differs from the saved filing")
