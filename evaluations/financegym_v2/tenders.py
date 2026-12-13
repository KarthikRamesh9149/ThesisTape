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


def eligible(data, cik, cutoff):
    index = json.loads(data)
    if str(index["cik"]).lstrip("0") != cik:
        raise ValueError("Wrong SEC filing directory")
    recent = index["filings"]["recent"]
    for fields in zip(*(recent[k] for k in FIELDS), strict=True):
        _, form, filed, _, _ = fields
        if form not in FORMS or filed > cutoff:
            continue
        row = [cik, *fields]
        try:
            identity(row, cutoff)
        except ValueError:
            continue
        yield row


def latest(data, cik, cutoff):
    per_form = {}
    for row in eligible(data, cik, cutoff):
        _, acc, form, _, stamp, _ = row
        # Read the original alongside the latest amendment, never infer unchanged terms.
        key = (datetime.fromisoformat(stamp), acc)
        if form not in per_form or key > per_form[form][0]:
            per_form[form] = key, row
    return [per_form[f][1] for f in FORMS if f in per_form]


REGULATORY = re.compile(
    r"\b(?:antitrust|HSR|Hart-Scott-Rodino|competition (?:bureau|act)|"
    r"regulatory (?:clearances?|approvals?)|waiting periods?)\b",
    re.IGNORECASE,
)
NEWS_DATE = re.compile(r"\b\d{1,2}/\d{1,2}/\d{4}\b")


def follow_notices(data, cik, cutoff, question, text, parent):
    """Treat dates in a proxy news digest as leads. Never follow its outgoing links."""
    if parent[2] != "DFAN14A" or parent[0] != cik or not REGULATORY.search(question):
        return []
    leads = set()
    dates = list(NEWS_DATE.finditer(text))
    for i, match in enumerate(dates):
        end = dates[i + 1].start() if i + 1 < len(dates) else len(text)
        if not REGULATORY.search(text[match.end() : min(end, match.end() + 200)]):
            continue
        try:
            stamp = datetime.strptime(match[0], "%m/%d/%Y").date().isoformat()
        except ValueError:
            continue
        if stamp < parent[3]:
            leads.add(stamp)
    if not leads:
        return []
    matches = [
        r for r in eligible(data, cik, cutoff) if r[2] == parent[2] and r[3] in leads
    ]
    return sorted(matches, key=lambda r: (r[3], r[4], r[1]), reverse=True)


SHARE_PRICE = re.compile(
    r"([$£€]|\b(?:USD|CAD|AUD|EUR|GBP))\s*(\d[\d,]*(?:\.\d+)?)"
    r"(?:\s+(?:per|a)\s+share|\s*/\s*share)\b",
    re.IGNORECASE,
)
PROPOSAL = re.compile(
    r"\b(?:discuss\w*|negotiat\w*|propos\w*|reject\w*|counteroffer\w*|"
    r"increas\w*|rais\w*|revis\w*|improv\w*)\b",
    re.IGNORECASE,
)
NOTICE = (
    "this communication contains forward-looking",
    "important additional information",
    "check the appropriate boxes",
)


def retain_proposal(blocks, selected):
    """Keep distinct discussion terms, without displacing an existing price or adding a slot."""
    slot = max(
        (
            i
            for i, text in enumerate(selected)
            if text.lower().startswith(NOTICE) and not SHARE_PRICE.search(text)
        ),
        key=lambda i: len(selected[i]),
        default=None,
    )
    if slot is None:
        return selected
    seen = {m.groups() for text in selected for m in SHARE_PRICE.finditer(text)}
    for text in blocks:
        if (
            not text.lower().startswith(NOTICE)
            and len(text) <= len(selected[slot])
            and PROPOSAL.search(text)
            and any(m.groups() not in seen for m in SHARE_PRICE.finditer(text))
        ):
            return [*selected[:slot], text, *selected[slot + 1 :]]
    return selected


def excerpts(raw, row, cutoff, question, *, retain_terms=True):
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
    selected = passages(blocks, query, question, limit=5)
    if retain_terms:
        selected = retain_proposal(blocks, selected)
    for block in selected:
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
    first_count = len(rows)
    result = []
    status = {
        "source": SOURCE,
        "extraction": 2,
        "index_sha256": digest(raw),
        "originals": [],
        "failures": {},
    }
    # Only the latest proxy can supply leads. Reuse empty primary slots once.
    for pos, row in enumerate(rows):
        url, _ = identity(row, cutoff)
        try:
            body = html(url, max_bytes=4_000_000)
            found = excerpts(body, row, cutoff, question)
        except (OSError, HTTPException, ValueError) as exc:
            status["failures"][row[1]] = getattr(exc, "code", type(exc).__name__)
            continue
        if not found:
            continue
        if pos < first_count and row[2] == "DFAN14A" and len(rows) < len(FORMS):
            text = " ".join(p.text for p in found)
            leads = follow_notices(raw, cik, cutoff, question, text, row)
            rows.extend(leads[: len(FORMS) - len(rows)])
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
        version = entry.get("extraction", 1)
        if type(version) is not int or version not in (1, 2):
            raise CaseError("Unknown tender extraction version")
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
            expected.extend(
                excerpts(raw, row, cutoff, question, retain_terms=version == 2)
            )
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
