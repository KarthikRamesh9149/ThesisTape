"""Follow dated CMA case pages to contemporaneous archived copies of regulator decisions."""

import re
from dataclasses import replace
from functools import lru_cache
from html.parser import HTMLParser
from http.client import HTTPException
from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from scripts.temporal_web import archived
from scripts.temporal_web import article as parse_article

from .evidence import day, digest, financial_angles, pdf_page_passages, select, tokens

INDEX = re.compile(
    r"https://web\.archive\.org/web/(\d{14})/(https://www\.gov\.uk/cma-cases/[a-z0-9-]+)"
)
ASSET = re.compile(
    r"https://assets\.publishing\.service\.gov\.uk/(?:media/[a-f0-9]{24}|government/uploads/system/uploads/attachment_data/file/\d+)/[A-Za-z0-9_.%()-]+\.pdf",
    re.IGNORECASE,
)
NEWS = re.compile(
    r"https://web\.archive\.org/web/(\d{14})/(https://www\.gov\.uk/government/news/[a-z0-9-]+)"
)
CASE_LINK = re.compile(r"(?:https://www\.gov\.uk)?/cma-cases/[a-z0-9-]+")


class CaseLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.targets = set()

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = (dict(attrs).get("href") or "").split("#", 1)[0]
            if CASE_LINK.fullmatch(href):
                self.targets.add(
                    "https://www.gov.uk" + href.removeprefix("https://www.gov.uk")
                )


DOCUMENT = re.compile(
    r"\b(?:provisional findings|possible remedies|final (?:report|decision)|remedies (?:notice|working paper)|(?:executive )?summary (?:of|on) (?:the )?(?:remittal|final report))\b",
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


def capture_reader(http):
    """Reuse the exact snapshot opened for the receipt, scoped to this gateway only."""

    @lru_cache(maxsize=4)
    def get(url):
        return http(url, max_bytes=2_500_000)

    def read(url, **options):
        if not re.fullmatch(
            r"https://web\.archive\.org/web/\d{14}id_/https://www\.gov\.uk/(?:government/news|cma-cases)/[a-z0-9-]+",
            url,
        ):
            return http(url, **options)
        if options.get("max_bytes", 2_500_000) < 2_500_000:
            return http(url, **options)
        return get(url)

    return read


def is_case(question):
    return bool(
        re.search(
            r"\b(?:CMA|Competition and Markets Authority)\b", question, re.IGNORECASE
        )
    )


def release_paragraph(p, cutoff):
    capture = NEWS.fullmatch(p.edition)
    return bool(
        p.kind == "wayback"
        and capture
        and p.locator.startswith("archived paragraph ")
        and day(p.available) <= day(cutoff)
        and capture[1][:8] == p.available.replace("-", "")
    )


def decision_context(candidates, question, cutoff, seen, chars):
    """Keep the regulator's defined market, order, and prior decision on remittal together.
    Operates only on already admitted, page-addressable decision PDFs.
    """
    if not re.search(
        r"\b(?:CMA|Competition and Markets Authority)\b", question, re.IGNORECASE
    ):
        return []
    pool = {}
    for p in candidates:
        if (
            p.kind != "publisher_pdf"
            or day(p.available) > day(cutoff)
            or not re.fullmatch(r"p\. [1-9]\d*", p.locator)
        ):
            continue
        if p.url != p.edition + "#page=" + p.locator[3:]:
            continue
        original = re.sub(r"^https://web\.archive\.org/web/\d{14}/", "", p.edition)
        if not ASSET.fullmatch(original) or not re.search(
            r"\b(?:final report|remittal|summary|final decision)\b",
            p.title,
            re.IGNORECASE,
        ):
            continue
        pool.setdefault((p.available, p.edition), []).append(p)
    if not pool:
        return []
    current, *history = sorted(pool, reverse=True)

    def introduction(key):
        return [p for p in pool[key] if p.locator == "p. 1"]

    def order(key):
        return [
            p
            for p in pool[key]
            if re.search(
                r"proportionate remedy|(?:decided|decision) to (?:block|prohibit)|must (?:sell|divest)|approved (?:by|purchaser)",
                p.text,
                re.IGNORECASE,
            )
        ]

    # Avoid topic repetition crowding out the actual change in a subsequent order.
    lead = introduction(current)
    candidates = [*lead[:2], *order(current)]
    if history and re.search(
        r"remit|reconsider|previous|original decision|change", question, re.IGNORECASE
    ):
        candidates.extend(introduction(history[0])[:1])
    out = []
    for p in [*candidates, *lead[2:]]:
        if p not in seen and p not in out and len(p.text) <= chars:
            out.append(p)
            chars -= len(p.text)
    return out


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
    news = {}
    for p in leads:
        if (
            p.kind == "wayback"
            and (item := NEWS.fullmatch(p.edition))
            and day(p.available) <= day(cutoff)
            and item[1][:8] == p.available.replace("-", "")
        ):
            news[item[1], item[2]] = p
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
    # A regulator's release is often indexed before the case. Use its historical
    # link as a lead only. Case and PDFs each require their OWN dated snapshot.
    if not indices and news:
        stamp, article = max(news)
        cache_key = ("news", stamp, article, question, cutoff)
        if cache_key not in cache:
            pointers = set()
            errors = {}
            extras = []
            try:
                page = http(
                    f"https://web.archive.org/web/{stamp}id_/{article}",
                    max_bytes=2500000,
                )
                title, blocks = parse_article(page)
                source = news[stamp, article]
                body = " ".join(blocks)
                if source.text in body and title == source.title:
                    for i, para in enumerate(blocks):
                        if len(para) <= 850 and re.search(
                            r"\b(?:has blocked|instructed|only way|no effective way|requires? [^.]{0,65} to sell|would result in a substantial|competitive constraint)\b",
                            para,
                            re.IGNORECASE,
                        ):
                            extras.append(
                                replace(
                                    source,
                                    text=para,
                                    locator=f"archived paragraph {i + 1}",
                                )
                            )
                        if len(extras) >= 4:
                            break
                links = CaseLinks()
                links.feed(page.decode("utf-8", errors="replace"))
                links.close()
                for url in sorted(
                    links.targets, key=lambda u: (-len(tokens(u) & tokens(question)), u)
                )[:2]:
                    if capture := archived(http, url, cutoff):
                        proof = capture["proof"]
                        if proof["original_url"].rstrip("/") == url and proof[
                            "capture"
                        ][:8] <= cutoff.replace("-", ""):
                            pointers.add((proof["capture"], proof["original_url"]))
                    else:
                        errors[url] = "No eligible case capture"
            except ERRORS as exc:
                errors[article] = getattr(exc, "code", type(exc).__name__)
            cache[cache_key] = pointers, errors, extras
        pointers, errors, extras = cache[cache_key]
        found.extend(extras)
        indices.update(pointers)
        failures.update(errors)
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
            # Contemporary case pages keep the original investigation below
            # the appeal. Preserve regulator order among equivalent editions.
            provisional = re.search(
                r"\bprovisional|possible remedies|consultation", question, re.IGNORECASE
            )
            decision = any(
                "final" in label.casefold() for label in parser.links.values()
            )
            links = sorted(
                parser.links.items(),
                key=lambda v: (
                    bool(
                        decision and not provisional and "final" not in v[1].casefold()
                    ),
                    -len(tokens(v[1]) & wanted),
                    "summary" not in v[1].casefold(),
                ),
            )
            if (
                not provisional
                and news
                and stamp[:8] < max(news)[0][:8]
                and not decision
            ):
                # A snapshot preceding the announcement only covers an earlier
                # phase. Don't attach the provisional remedy as a final order.
                links = []
            if not links:
                errors[case_url] = "No matching dated attachment label"
            for url, title in links[:2]:
                try:
                    pdf_rows = fetch_attachment(http, url, title, question, cutoff)
                    if not pdf_rows:
                        errors[url] = "No eligible archived decision text"
                    saved.extend(pdf_rows)
                except ERRORS as exc:
                    errors[url] = getattr(exc, "code", type(exc).__name__)
        except ERRORS as exc:
            errors[case_url] = getattr(exc, "code", type(exc).__name__)
        cache[key] = saved, errors
        found.extend(saved)
        failures.update(errors)
    return found, failures
