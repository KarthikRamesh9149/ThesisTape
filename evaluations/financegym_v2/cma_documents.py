"""Follow dated CMA case pages to contemporaneous archived copies of regulator decisions."""

import re
from dataclasses import replace
from html.parser import HTMLParser
from http.client import HTTPException
from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from scripts.temporal_web import archived

from .evidence import day, digest, financial_angles, pdf_page_passages, select, tokens

INDEX = re.compile(
    r"https://web\.archive\.org/web/(\d{14})/(https://www\.gov\.uk/cma-cases/[a-z0-9-]+)"
)
ASSET = re.compile(
    r"https://assets\.publishing\.service\.gov\.uk/(?:media/[a-f0-9]{24}|government/uploads/system/uploads/attachment_data/file/\d+)/[A-Za-z0-9_.%()-]+\.pdf",
    re.IGNORECASE,
)
DOCUMENT = re.compile(
    r"\b(?:provisional findings|possible remedies|final (?:report|decision)|remedies (?:notice|working paper))\b",
    re.IGNORECASE,
)
ERRORS = (OSError, HTTPException, ValueError, KeyError, PyPdfError)


class Attachments(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.url = ""
        self.label = []
        self.links = {}

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            url = dict(attrs).get("href") or ""
            self.url = url if ASSET.fullmatch(url) else ""
            self.label = []

    def handle_data(self, data):
        if self.url:
            self.label.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.url:
            label = " ".join("".join(self.label).split())
            if DOCUMENT.search(label) and not re.search(
                r"\b(?:response|submission|comments?)s?\b", label, re.IGNORECASE
            ):
                self.links[self.url] = label.split(" (PDF")[0]
            self.url = ""


def operative_passages(candidates, question, cutoff, chars=1800):
    """Select the regulator's options, response deadline and competition finding from original pages."""
    if not re.search(
        r"\b(?:CMA|Competition and Markets Authority)\b", question, re.IGNORECASE
    ):
        return []
    spans = []
    if re.search(r"\bremed(?:y|ies)\b", question, re.IGNORECASE):
        spans.extend(
            (
                r"\b(?:we are|the (?:CMA|inquiry group) is) considering (?:the )?(?:following|possible) [^:]{0,100}: [^:]{15,550}?(?= \d+\. [A-Z]|$)",
                r"\b(?:the CMA invites|we invite) (?:written )?(?:comments|views|responses|representations) [^.]{1,230}?\b\d{1,2} [A-Z][a-z]+ 20\d{2}\b",
            )
        )
    if re.search(r"competit|object|concern", question, re.IGNORECASE):
        spans.append(
            r"\b(?:we have|the CMA has) provisionally (?:found|concluded) [^.]{1,200}?(?:close competitor|competitive constraint)[^.]{0,350}\."
        )
    pages = {}
    for p in candidates:
        stamp, sep, original = p.edition.removeprefix(
            "https://web.archive.org/web/"
        ).partition("/")
        page = re.fullmatch(r"p\. ([1-9]\d*)", p.locator)
        if (
            p.kind == "publisher_pdf"
            and p.publisher == "UK Competition and Markets Authority"
            and p.page_views
            and page
            and p.edition.startswith("https://web.archive.org/web/")
            and sep
            and re.fullmatch(r"\d{14}", stamp)
            and ASSET.fullmatch(original)
            and p.available <= cutoff
            and stamp[:8] == p.available.replace("-", "")
            and p.url == p.edition + "#page=" + page[1]
        ):
            pages.setdefault((p.edition, int(page[1])), p)
    found = []
    for pattern in spans:
        for key in sorted(pages):
            p = pages[key]
            match = re.search(pattern, p.page_views[0], re.IGNORECASE)
            if match and len(match[0]) <= chars:
                found.append(replace(p, text=match[0]))
                chars -= len(match[0])
                break
    return found


def fetch_attachment(http, url, title, question, cutoff):
    raw = None

    def fetch(link, *, max_bytes=6_000_000):
        nonlocal raw
        value = http(link, max_bytes=min(max_bytes, 6_000_000))
        if "id_/" in link:
            if not value.startswith(b"%PDF-"):
                raise ValueError("The archived attachment is not a PDF")
            raw = value
        return value

    # Reuse the archive service's exact original-URL, timestamp and cutoff checks.
    edition = archived(fetch, url, cutoff)
    if not edition or not raw:
        return []
    if edition["proof"]["original_sha256"] != digest(raw):
        raise ValueError("Archived attachment bytes differ from the capture receipt")
    pdf = PdfReader(BytesIO(raw))
    if len(pdf.pages) > 160:
        return []
    start = " ".join((p.extract_text() or "") for p in pdf.pages[:2])
    if not re.search(
        r"\b(?:CMA|competition (?:and|&) markets authority|inquiry group)\b",
        start,
        re.IGNORECASE,
    ):
        return []
    found = []
    for i, page in enumerate(pdf.pages, 1):
        found.extend(
            pdf_page_passages(
                title,
                edition["url"],
                "UK Competition and Markets Authority",
                edition["available"],
                i,
                page,
                page.extract_text() or "",
            )
        )
    focused = operative_passages(found, question, cutoff)
    selected = select(
        found,
        [question, *financial_angles(question), title],
        cutoff,
        limit=12,
        chars=9800,
    )
    return list(dict.fromkeys([*focused, *selected.values()]))


def documents(leads, question, cutoff, http, cache):
    indices = set()
    for p in leads:
        m = INDEX.fullmatch(p.edition)
        if (
            p.kind == "wayback"
            and m
            and p.available <= cutoff
            and m[1][:8] == p.available.replace("-", "")
        ):
            day(p.available)
            indices.add((m[1], m[2]))
    found, failures = [], {}
    for stamp, case_url in sorted(indices, reverse=True)[:1]:
        key = (stamp, case_url, question, cutoff)
        if key in cache:
            saved, errors = cache[key]
            found.extend(saved)
            failures.update(errors)
            continue
        saved, errors = [], {}
        try:
            listing = http(
                f"https://web.archive.org/web/{stamp}id_/{case_url}",
                max_bytes=2_500_000,
            )
            parser = Attachments()
            parser.feed(listing.decode("utf-8", errors="replace"))
            parser.close()
            wanted = tokens(question)
            links = sorted(
                parser.links.items(),
                key=lambda v: (
                    -len(tokens(v[1]) & wanted),
                    "summary" not in v[1].casefold(),
                    v[0],
                ),
            )
            for url, title in links[:2]:
                try:
                    saved.extend(fetch_attachment(http, url, title, question, cutoff))
                except ERRORS as exc:
                    errors[url] = getattr(exc, "code", type(exc).__name__)
        except ERRORS as exc:
            errors[case_url] = getattr(exc, "code", type(exc).__name__)
        cache[key] = saved, errors
        found.extend(saved)
        failures.update(errors)
    return found, failures
