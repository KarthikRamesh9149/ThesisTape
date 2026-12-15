"""Admit dated editions before ranking. Every passage retains its original location."""

import functools
import io
import json
import math
import re
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass, field, fields, replace
from datetime import date
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener
from zoneinfo import ZoneInfo

from pypdf import PdfReader

from scripts.focused_archive import check_source, terms
from scripts.run_checkpoint import publish
from scripts.temporal_web import DELAYS, NEXT, RATE_LOCK, NoRedirect

from . import release_tables, statcan_accounts, statcan_cpi, statcan_labour
from .filing_pages import (
    INTENTS,
    disclosure_rows,
    missing_formula_rows,
    row_chunks,
    statement_rows,
)

ROOT = Path(__file__).resolve().parent
CACHE = ROOT.parents[1] / "runs/financegym-v2/editions"


def digest(raw):
    return sha256(raw).hexdigest()


def clean(text):
    return " ".join(text.split())


def day(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Expected an ISO calendar day")
    return date.fromisoformat(value)


@dataclass(frozen=True)
class Passage:
    title: str
    url: str
    edition: str
    publisher: str
    available: str
    kind: str
    locator: str
    text: str
    # Shared by every excerpt of one page; never send the full page to the model.
    page_views: tuple[str, ...] = field(
        default=(), compare=False, hash=False, repr=False
    )

    def public(self):
        return {
            f.name: getattr(self, f.name)
            for f in fields(self)
            if f.name != "page_views"
        }


def editions():
    rows = json.loads((ROOT / "editions.json").read_bytes())
    if len({r["id"] for r in rows}) != len(rows) or len(
        {r["url"] for r in rows}
    ) != len(rows):
        raise ValueError("Duplicate publisher edition")
    for row in rows:
        if not re.fullmatch(r"[0-9a-f]{64}", row["sha256"]) or day(
            row["available"]
        ) < day(row["date"]):
            raise ValueError("Bad edition registration")
    return rows


def publisher_bytes(url, *, max_bytes=18_000_000, accept="application/pdf"):
    """Read a caller-approved edition without redirection, within its byte limit."""
    host = urlsplit(url).hostname
    if host in {"www.sec.gov", "data.sec.gov"}:
        # Share the host schedule with the registered V1 archive reader.
        with RATE_LOCK:
            now = time.monotonic()
            slot = max(now, NEXT.get(host, now))
            NEXT[host] = slot + DELAYS[host]
        time.sleep(max(0, slot - now))
    request = Request(
        url,
        headers={
            "User-Agent": "ThesisTape public research / source verification",
            "Accept": accept,
            "Accept-Encoding": "identity",
        },
    )
    with build_opener(NoRedirect()).open(request, timeout=35) as reply:
        if reply.status != 200 or reply.geturl() != url:
            raise ValueError("Publisher did not return the requested edition")
        data = reply.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("Publisher edition exceeds the byte limit")
    return data


def fetch(cache=CACHE, *, rows=None):
    """Download the exact file named in each frozen publisher registration."""
    for row in editions() if rows is None else rows:
        target = cache / (row["sha256"] + ".pdf")
        if target.exists():
            if digest(target.read_bytes()) != row["sha256"]:
                raise ValueError(f"Changed cached edition: {row['id']}")
            continue
        data = publisher_bytes(row["url"])
        if digest(data) != row["sha256"]:
            raise ValueError(
                f"Publisher bytes differ from frozen registration: {row['id']}"
            )
        cache.mkdir(parents=True, exist_ok=True)
        publish(target, data)


def chunks(text, size=850):
    words = clean(text).split()
    buf = []
    length = 0
    for word in words:
        if buf and length + len(word) > size:
            yield " ".join(buf)
            buf = buf[-18:]
            length = sum(len(w) + 1 for w in buf)
        buf.append(word)
        length += len(word) + 1
    if buf:
        yield " ".join(buf)


def page_chunks(page, plain=None, *, layout=None):
    """Keep the narrative reading order and offer the publisher's column layout for numerical tables."""
    original = (page.extract_text() or "") if plain is None else plain
    if layout is None:
        layout = page.extract_text(extraction_mode="layout") or ""
    # PDF layout padding can contain thousands of spaces. Split columns once per line.
    table_lines = sum(
        sum(bool(re.match(r"[$(−-]?\d", col)) for col in re.split(r"\s{2,}", line)) >= 3
        for line in layout.splitlines()
    )
    variants = [original] if original else [layout]
    if original and table_lines >= 2 and clean(layout) != clean(original):
        variants.append(layout)
    blocks = [block for text in variants for block in chunks(text) if len(block) >= 20]
    if table_lines >= 2:
        blocks.extend(row for row in row_chunks(layout) if len(row) >= 20)
    return tuple(dict.fromkeys(blocks))


def pdf_page_passages(title, url, publisher, available, page_number, page, plain=None):
    """Construct search excerpts and retain their original page text for bounded expansion."""
    plain = (page.extract_text() or "") if plain is None else plain
    layout = page.extract_text(extraction_mode="layout") or ""
    views = tuple(dict.fromkeys(v for v in (clean(plain), clean(layout)) if v))
    base = Passage(
        title,
        f"{url}#page={page_number}",
        url,
        publisher,
        available,
        "publisher_pdf",
        f"p. {page_number}",
        "",
        views,
    )
    for text in page_chunks(page, plain, layout=layout):
        yield replace(base, text=text)
    for text in release_tables.table_sections(layout):
        yield replace(base, kind=release_tables.TABLE_KIND, text=text, page_views=())
    if publisher == "Bureau of Economic Analysis" and (
        sales := release_tables.real_sales(layout)
    ):
        yield replace(base, kind=release_tables.TABLE_KIND, text=sales, page_views=())
    if publisher == "Statistics Canada":
        for text in statcan_accounts.demand_tables(layout):
            yield replace(
                base, kind=release_tables.TABLE_KIND, text=text, page_views=()
            )


def printed_date(d, text):
    variants = (f"{d:%B} {d.day}, {d.year}", f"{d.day} {d:%B %Y}", d.isoformat())
    norm = lambda s: re.sub(r"\W", "", s).lower()
    return any(norm(v) in norm(text) for v in variants)


def pdf_passages(row, raw):
    return _pdf_passages(json.dumps(row, sort_keys=True), raw)


@functools.lru_cache(maxsize=32)
def _pdf_passages(frozen_row, raw):
    row = json.loads(frozen_row)
    if digest(raw) != row["sha256"]:
        raise ValueError("Edition bytes have changed")
    if not raw.startswith(b"%PDF-"):
        raise ValueError("Publisher returned a non-PDF response")
    pdf = PdfReader(io.BytesIO(raw))
    if "pages" in row and len(pdf.pages) != row["pages"]:
        raise ValueError("Edition pagination changed")
    pages = [p.extract_text() or "" for p in pdf.pages]
    dates = (
        [pdf.metadata.creation_date, pdf.metadata.modification_date]
        if pdf.metadata
        else []
    )
    if not any(dates):
        raise ValueError("Missing PDF edition timestamp")
    zone = ZoneInfo(row["zone"])
    for value in filter(None, dates):
        local = value.astimezone(zone) if value.tzinfo else value
        if local.date() > day(row["available"]):
            raise ValueError("PDF edition postdates availability")
    if not printed_date(day(row["date"]), " ".join(pages[:2] + pages[-3:])):
        raise ValueError(f"No printed date witness for {row['id']}")
    return tuple(
        passage
        for i, page in enumerate(pdf.pages, 1)
        for passage in pdf_page_passages(
            row["title"],
            row["url"],
            row["publisher"],
            row["available"],
            i,
            page,
            pages[i - 1],
        )
    )


def local_passages(cutoff, cache=CACHE):
    limit = day(cutoff)
    result = []
    for row in editions():
        if day(row["available"]) <= limit:
            result.extend(
                pdf_passages(row, (cache / (row["sha256"] + ".pdf")).read_bytes())
            )
    return result


def archived_passages(search, cutoff):
    if search["request"]["max_date"] != cutoff:
        raise ValueError("Search used a different cutoff")
    out = []
    for source in search["sources"]:
        s = check_source(source, cutoff)
        edition = s["url"].partition("#:~:text=")[0]
        publisher = urlsplit(s["proof"].get("original_url", edition)).hostname
        for block in s["blocks"]:
            for excerpt in chunks(block):
                if len(excerpt) >= 20:
                    out.append(
                        Passage(
                            s["title"],
                            s["url"],
                            edition,
                            publisher,
                            s["available"],
                            s["kind"],
                            s["proof"].get("locator", "archived passage"),
                            excerpt,
                        )
                    )
    return out


@functools.lru_cache(maxsize=24000)
def tokens(text):
    text = unicodedata.normalize("NFKC", text)
    return frozenset(terms(text) | set(re.findall(r"(?<!\d)\d+\.\d+%?(?!\d)", text)))


_DELIVERY_QUERY = re.compile(
    r"\b(?:browser|livestream|webcast|release calendar|announcement time|"
    r"publication schedule|how often|when (?:does|will|is|are)|what time|frequency)\b",
    re.IGNORECASE,
)
_ARCHIVE_NOTICE = re.compile(
    r"(?:our (?:web)?site does not support the browser you are using\.|"
    r"(?:for a better browsing experience )?update (?:your browser|to a compatible browser[^.]*?)\.|"
    r"(?:we publish our )?(?:monetary )?policy statement (?:\([a-z]+\) )?quarterly\.|"
    r"this page provides a timeline of [^.]{1,60} decisions, with links to the related media releases\.|"
    r"(?:media|press) conference starts at \d{1,2}(?::\d\d)?\s*[ap]m\.|"
    r"(?:we will (?:put|post) a )?link to the livestream(?: here before it starts)?\.|"
    r"announcements are made to financial markets at \d{1,2}\s*[ap]m[^.]{0,110}\.|"
    r"we reserve the right to make changes to timing [^.]{0,72}\.|"
    r"in that unlikely event, [^.]{0,80} warning as possible\.)",
    re.IGNORECASE,
)


def archive_notice_only(text):
    """Screen navigation for ranking only. Keep any accompanying statement or data intact."""
    if re.search(r"[%$£€¥]|\d(?!\d|:|\s*[ap]m\b)", text, re.IGNORECASE):
        return False
    rest, removed = _ARCHIVE_NOTICE.subn(" ", text)
    return bool(removed) and all(
        part.casefold()
        in {
            "our",
            "about",
            "the",
            "and",
            "of",
            "central",
            "bank",
            "monetary",
            "policy",
            "statement",
            "ocr",
            "decisions",
            "media",
            "release",
        }
        for part in re.findall(r"[a-zA-Z]+", rest)
    )


def select(candidates, queries, cutoff, *, limit=16, chars=11500):
    """One relevant passage per requested angle first, then rotate. Stable across input order."""
    cutoff_day = day(cutoff)
    if not queries or not all(clean(q) for q in queries) or limit < 1 or chars < 1:
        raise ValueError("Invalid retrieval request")
    unique = {}
    delivery = any(_DELIVERY_QUERY.search(q) for q in queries)
    for p in candidates:
        if p.kind == release_tables.TABLE_KIND or day(p.available) > cutoff_day:
            continue
        if urlsplit(p.url).scheme != "https" or not urlsplit(p.url).hostname:
            continue
        if not delivery and p.kind == "wayback" and archive_notice_only(p.text):
            continue
        key = (p.edition, p.locator, p.text)
        if key not in unique or p.url < unique[key].url:
            unique[key] = p
    rows = sorted(unique.values(), key=lambda p: (p.edition, p.locator, p.text, p.url))
    if not rows:
        return {}

    def indexed_text(p):
        # Financing clauses often use the defined term "Facilities". Index their
        # filing context, while leaving the quoted text and link unmodified.
        if p.kind == "sec_tender" and p.locator.startswith("EX-99.(B)"):
            return p.title + " " + p.text
        if p.kind != "sec_xbrl":
            return p.text
        tag = p.text.partition(" = ")[0]
        label = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", tag)
        if tag in {
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "Revenues",
            "SalesRevenueNet",
        }:
            label += " revenue net sales"
        return label + " " + p.text

    indexed = [
        (tokens(p.title), tokens(indexed_text(p)), tokens(p.publisher)) for p in rows
    ]
    freq = Counter(
        t for title, body, publisher in indexed for t in title | body | publisher
    )
    weight = {t: math.log1p((len(rows) + 1) / (count + 1)) for t, count in freq.items()}
    # Context shared by all clauses keeps generic questions about "the outlook" tied to the same issuer.
    global_words = set().union(*(tokens(q) for q in queries))
    query_parts = list(queries)
    for q in queries:
        bits = re.split(r"(?i),\s+|\s+(?:and|against|versus|as well as|even as)\s+", q)
        query_parts += [
            bit for bit in bits if len(bits) > 1 and 2 <= len(tokens(bit)) <= 15
        ]
    rank_queries = []
    for q in dict.fromkeys(query_parts):
        wanted = tokens(q)
        pairs = {
            v.lower() for v in re.findall(r"(?<!\w)[A-Z][a-z]+(?: [A-Z][a-z]+)+", q)
        }
        scores = []
        for idx, (title, body, publisher) in enumerate(indexed):
            common = wanted & body
            if not common:
                continue
            row = rows[idx]
            score = sum(weight[t] for t in sorted(common))
            score += 0.55 * sum(weight[t] for t in sorted(wanted & title))
            score += 0.35 * sum(weight[t] for t in sorted(wanted & publisher))
            score += 0.40 * sum(
                weight[t] for t in sorted(global_words & (title | publisher))
            )
            score += 4 * sum(phrase in row.text.lower() for phrase in pairs)
            text_lower = row.text.lower()
            if row.kind == "sec_current_report":
                score *= 1.9
                if " statement " in row.locator:
                    score += 8
                if " table " in row.locator and re.search(
                    r"transaction|traffic|comparable", text_lower
                ):
                    score += 9
                if re.search(
                    r"expected to close|share(s)? for each|synergies|operating income margin|expects a comparable",
                    text_lower,
                ):
                    score += 6
            if (
                row.kind == "publisher_pdf"
                and row.publisher == "Statistics Canada"
                and statcan_cpi.relevant(" ".join(queries))
            ):
                if statcan_cpi.cover_period([row]):
                    score *= 2
                elif "gasoline" in text_lower or "shelter" in text_lower:
                    score *= 1.4
            if (
                row.kind == "publisher_pdf"
                and row.publisher == "Statistics Canada"
                and row.locator == "p. 1"
                and statcan_labour.relevant(" ".join(queries))
                and statcan_labour.cover_period([row])
                and re.search(
                    r"\bunemployment rate\b.{0,50}\d(?:\.\d)?\s*%",
                    row.text,
                    re.IGNORECASE,
                )
            ):
                score = score * 2 + 20
            if row.kind == "sec_tender":
                if text_lower.startswith(
                    (
                        "important additional information",
                        "this communication contains forward-looking",
                        "check the appropriate boxes",
                    )
                ):
                    score *= 0.12
                if (
                    row.locator.startswith("EX-99.(B)")
                    and {"funding", "financing", "debt", "commitments"} & wanted
                ):
                    score += 5
            if row.kind == "sec_xbrl":
                label = re.sub(
                    r"(?<=[a-z])(?=[A-Z])", " ", row.text.partition(" = ")[0]
                ).casefold()
                if any(phrase in label for phrase in pairs) or (
                    ("revenue" in wanted or "sales" in wanted)
                    and label.startswith(("revenue", "sales revenue"))
                ):
                    score += 8
            if row.kind == "publisher_pdf":
                page = int(row.locator.split()[-1])
                score *= 1.3 + 0.80 / page**0.5
                if re.search(
                    r"(?:from|between|revised to|increased|decreased|rose|fell|contracting|edged up) [^.!?]{0,20}\d",
                    text_lower,
                ):
                    score *= 1.15
                if re.search(
                    r"component of statistics canada catalogue|related information|forward.looking statements",
                    text_lower,
                ):
                    score *= 0.78
            if "guidance" in wanted and re.search(
                r"(?i)(?:guidance.{0,35}(?:revised|raised|lowered|increased|reduced)|(?:raised|lowered|revised).{0,25}guidance)",
                row.text,
            ):
                score *= 1.65
            scores.append((-score, idx))
        rank_queries.append(sorted(scores))
    # The top result for a new sub-clause gets a chance before second results for broad queries.
    lists = rank_queries
    chosen, counts, cost = [], Counter(), 0
    if limit >= 4:
        for i in statement_rows(rows, queries, min(5, limit // 3)):
            if cost + len(rows[i].text) <= chars:
                chosen.append(i)
                counts[rows[i].edition] += 1
                cost += len(rows[i].text)
    while len(chosen) < limit:
        before = len(chosen)
        for ranked in lists:
            choices = [
                (s / (1 + 0.40 * counts[rows[i].edition]), i)
                for s, i in ranked
                if i not in chosen and cost + len(rows[i].text) <= chars
            ]
            if choices:
                i = min(choices)[1]
                chosen.append(i)
                counts[rows[i].edition] += 1
                cost += len(rows[i].text)
            if len(chosen) == limit:
                break
        if len(chosen) == before:
            break
    return {f"P{n}": rows[i] for n, i in enumerate(chosen, 1)}


def open_pages(initial, candidates, requests, cutoff, *, chars=6400):
    """Open behind a visible citation and find related passages elsewhere in that original edition."""
    more = {}
    seen = set(initial.values())
    remaining = chars
    for req in requests:
        if req.passage not in initial:
            raise ValueError("Page opening must reference a returned passage")
        anchor = initial[req.passage]
        if anchor.kind != "publisher_pdf":
            continue
        edition = [
            p
            for p in candidates
            if p.edition == anchor.edition
            and p not in seen
            and day(p.available) <= day(cutoff)
        ]
        page = [p for p in edition if p.locator == anchor.locator]
        ranked = {}
        # Each request receives its own share, so one long release cannot exhaust every other lookup.
        allowance = min(remaining, max(1, chars // max(1, len(requests))))
        if edition and allowance:
            near = select(page, [req.find], cutoff, limit=1, chars=allowance)
            for p in near.values():
                ranked[p] = p
                allowance -= len(p.text)
            if allowance:
                hits = select(
                    [p for p in edition if p not in ranked],
                    [req.find],
                    cutoff,
                    limit=4,
                    chars=allowance,
                )
                ranked.update({p: p for p in hits.values()})
        for p in ranked.values():
            more[f"P{len(initial) + len(more) + 1}"] = p
            seen.add(p)
            remaining -= len(p.text)
    return more


def financial_angles(question):
    """Instrument-specific leads. These are search terms, never evidence or assumed outcomes."""
    angles = [
        (
            r"\b(?:competition and markets authority|CMA)\b.*\b(?:remedy|remedies)\b|\b(?:remedy|remedies)\b.*\b(?:competition and markets authority|CMA)\b",
            (
                "possible structural remedies prohibition divestiture of overlapping operations",
                "invites comments on possible remedies deadline for responses",
                "loss of a close competitor competitive constraint innovation product development",
            ),
        ),
        (
            r"ramp[ -]?up|productive capacity|mine extension|production guidance",
            (
                "production guidance revised volume output range previous outlook",
                "unit cost guidance cash cost per unit revised previously disclosed",
            ),
        ),
        (
            r"divest|stake sale|proceeds|consideration",
            (
                "purchase consideration equity value enterprise value net cash proceeds adjustments",
            ),
        ),
        (
            r"domestic demand|retail sales|unemployment rate",
            (
                "real final domestic demand household consumption growth",
                "volume terms retail sales real growth employment unemployment rate",
            ),
        ),
        (
            r"remittal|tribunal|regulatory remedy|disposal requirement|competition authority",
            (
                "relevant markets competition constraints online retail suppliers evidence",
                "final conclusion remedy divestiture full disposal required substantial lessening of competition",
            ),
        ),
        (
            r"rate decision|target range|monetary policy",
            (
                "decision target range dissent preferred incoming inflation employment balance of risks",
            ),
        ),
    ]
    return [
        find
        for pattern, queries in angles
        if re.search(pattern, question, re.IGNORECASE)
        for find in queries
    ]


def operating_margin_evidence(initial, candidates, question, end, budget):
    """Keep a reported margin and the same issuer's two quarterly operands together."""
    if not re.search(r"\boperating (?:profit )?margins?\b", question, re.IGNORECASE):
        return []
    from decimal import Decimal

    pairs = {}
    existing = set(initial.values())
    fact = re.compile(
        r"(OperatingIncomeLoss|Revenues|RevenueFromContractWithCustomerExcludingAssessedTax|SalesRevenueNet)"
        r" = (-?\d+(?:\.\d+)?) ([A-Z]{3}); period (\d{4}-\d\d-\d\d) to (\d{4}-\d\d-\d\d)\. SEC 10-Q filed (\d{4}-\d\d-\d\d)\."
    )
    for p in dict.fromkeys(candidates):
        if p.kind != "sec_xbrl" or day(p.available) > end:
            continue
        m = fact.fullmatch(p.text)
        if not m or m[6] > end.isoformat() or not m[5] <= m[6] <= p.available:
            continue
        try:
            if not 75 <= (day(m[5]) - day(m[4])).days <= 105:
                continue
        except ValueError:
            continue
        key = (m[5], p.publisher, p.edition, m[3], m[4])
        metric = "numerator" if m[1] == "OperatingIncomeLoss" else "denominator"
        pairs.setdefault(key, {}).setdefault(metric, []).append((p, Decimal(m[2])))
    for (period, issuer, _, _, _), values in sorted(pairs.items(), reverse=True):
        if any(len(values.get(k, [])) != 1 for k in ("numerator", "denominator")):
            continue
        income, x = values["numerator"][0]
        sales, y = values["denominator"][0]
        names = {
            s
            for s in re.findall(r"[a-z0-9]{3,}", issuer.lower())
            if s
            not in {
                "the",
                "inc",
                "plc",
                "company",
                "corporation",
                "corp",
                "group",
                "holdings",
                "limited",
                "ltd",
            }
        }
        names &= set(re.findall(r"[a-z0-9]+", question.lower()))
        if y <= 0 or not names:
            continue
        anchors = [p for p in (income, sales) if p in existing]
        if not anchors and len(pairs) > 1:
            continue
        add = [p for p in (income, sales) if p not in existing]
        left = budget - sum(len(p.text) for p in add)
        if left < 0:
            continue
        # The issuer's original slide is useful when the printed period and
        # rate agree with the accession. The computed check never becomes a claim.
        when = day(period)
        qtr = rf"\bQ{(when.month - 1) // 3 + 1}[- ]{when.year}\b"
        for p in candidates:
            if (
                p.kind != "wayback"
                or p in existing
                or len(p.text) > left
                or not when <= day(p.available) <= end
                or not (names & set(re.findall(r"[a-z0-9]+", p.publisher.lower())))
                or not re.search(qtr, p.text, re.IGNORECASE)
            ):
                continue
            mark = re.search(
                r"(?<![-\d.(])(\d{1,3}\.\d{1,2})%\s+operating margin\b",
                p.text,
                re.IGNORECASE,
            )
            if mark and abs(Decimal(mark[1]) - x * 100 / y) <= Decimal("0.5").scaleb(
                -len(mark[1].split(".")[1])
            ):
                add.append(p)
                break
        return add
    return []


GUIDANCE = re.compile(
    r"\b(?:guidance|outlook|targets?|full.year forecast)\b", re.IGNORECASE
)
POSITION = re.compile(
    r"\b(?:stock sale|share sale|ownership|holding[s]?|stake|insider|shareholders?)\b",
    re.IGNORECASE,
)


def missing_comparison_rows(candidates, existing, question, end, budget):
    """Return specific targets and after-sale holdings before broader context consumes the budget."""
    selected = []
    for pattern, signal in (
        (
            GUIDANCE,
            r"\b(?:guidance|targets?|outlook|expects?|forecasts?)\b.{0,190}\b\d[\d,.]*\s+(?:commercial |total )?(?:deliveries|aircraft|units?|vehicles?|shipments?|subscribers?)\b",
        ),
        (
            POSITION,
            r"\b(?:now (?:owns?|holds?)|still (?:owns?|holds?)|remaining (?:holding|stake) (?:was|of)|retained)\s+(?:approximately |about |roughly )?[\d,.]+(?: (?:million|billion|thousand))? (?:common )?shares?\b",
        ),
    ):
        if not pattern.search(question):
            continue
        hits = [
            p
            for p in candidates
            if p.kind
            in {"wayback", "sec_filing", "sec_current_report", "publisher_pdf"}
            and p not in existing
            and p not in selected
            and day(p.available) <= end
            and len(p.text) <= budget
            and re.search(signal, p.text, re.IGNORECASE)
        ]
        if hits:
            best = max(
                hits,
                key=lambda p: (
                    len(tokens(question) & tokens(p.text)),
                    p.available,
                    -len(p.text),
                ),
            )
            selected.append(best)
            budget -= len(best.text)
    return selected


def membership_context(initial, candidates, question, end, chars):
    """Keep one quantified customer-base comparison from the same earnings exhibit."""
    if not re.search(
        r"\b(?:traffic|footfall|ticket|visits?|renewals?|loyalty|memberships?|retention|transactions?)\b",
        question,
        re.IGNORECASE,
    ):
        return []
    metric = re.compile(
        r"\b(?:(?:active|paid|paying) (?:[^|\s]+ ){0,3}(?:member(?:ship)?s?|subscribers?|customers?)|renewal rates?)\b",
        re.IGNORECASE,
    )
    editions = {
        (p.edition, p.available)
        for p in initial.values()
        if p.kind == "sec_current_report" and day(p.available) <= end
    }
    matches = {}
    for p in candidates:
        if (
            p.kind != "sec_current_report"
            or (p.edition, p.available) not in editions
            or len(p.text) > min(chars, 650)
            or not metric.search(p.text)
            or not re.search(r"\d+(?:\.\d+)?\s*%", p.text)
            or not re.search(
                r"\b(?:year.over.year|prior year|from|versus|compared|up|down|rose|fell)\b",
                p.text,
                re.IGNORECASE,
            )
            or any(
                a.edition == p.edition and metric.search(a.text) and "%" in a.text
                for a in initial.values()
            )
        ):
            continue
        if re.search(
            r"\b(?:will|expects?|outlook|guidance|aims?|projects?|forecast)\b",
            p.text,
            re.IGNORECASE,
        ):
            continue
        matches[p] = (
            bool(re.search(r"\d+[ -]day\b|\brenewal rate\b", p.text, re.IGNORECASE)),
            len(tokens(question) & tokens(p.text)),
            -len(p.text),
            p.text,
        )
    return [max(matches, key=matches.get)] if matches else []


def seasonal_revenue_evidence(initial, candidates, question, end, chars):
    """Retain a single issuer's complete interim-to-year-end sales comparison."""
    from . import filing_quarters

    period = filing_quarters.guidance_period(question)
    if not period:
        return []
    year, q = period
    label = "first half" if q == 2 else "first nine months"
    scopes = (
        f"Form 10-Q, fiscal {year} {label} revenue, ",
        f"Form 10-Q, prior fiscal {year - 1} {label} revenue, ",
        f"Form 10-K, prior fiscal {year - 1} full year revenue, ",
    )
    existing = set(initial.values())
    groups = {}
    for p in dict.fromkeys([*initial.values(), *candidates]):
        if p.kind != "sec_xbrl" or day(p.available) > end:
            continue
        issuer = re.match(r"https://www\.sec\.gov/Archives/edgar/data/(\d+)/", p.url)
        fact = re.fullmatch(
            r"(\w+) = -?\d+(?:\.\d+)? ([A-Z]{3}); period (\d{4}-\d\d-\d\d to \d{4}-\d\d-\d\d)\. SEC (10-[KQ]) filed (\d{4}-\d\d-\d\d)\.",
            p.text,
        )
        if (
            not issuer
            or not fact
            or fact[1] not in filing_quarters.REVENUE
            or fact[5] != p.available
        ):
            continue
        for index, name in enumerate(scopes):
            if p.locator == name + fact[3] and name.startswith("Form " + fact[4] + ","):
                key = issuer[1], fact[1], fact[2]
                groups.setdefault(key, {}).setdefault(index, []).append(p)
    retained = []
    for rows in groups.values():
        if len(rows) != 3 or any(len(group) != 1 for group in rows.values()):
            continue
        current, prior, annual = (rows[i][0] for i in range(3))
        if not prior.available < annual.available < current.available:
            continue
        if not any(p.edition == current.edition for p in existing):
            continue
        retained.append([p for p in (current, prior, annual) if p not in existing])
    if len(retained) != 1 or sum(len(p.text) for p in retained[0]) > min(1000, chars):
        return []
    return retained[0]


def find_primary(initial, candidates, question, cutoff, *, chars=3600):
    """Search within the most relevant original publisher edition for a requested financial distinction."""
    from . import (
        cma_documents,
        federal_register,
        ownership,
        policy_documents,
        stats_nz,
        trade_fact_sheets,
    )

    candidates = list(candidates)
    budget = chars
    end = day(cutoff)
    history = operating_margin_evidence(initial, candidates, question, end, chars)
    chars -= sum(len(p.text) for p in history)
    for p in seasonal_revenue_evidence(initial, candidates, question, end, chars):
        if p not in history:
            history.append(p)
            chars -= len(p.text)
    for p in missing_comparison_rows(
        candidates, initial.values(), question, end, chars
    ):
        if p not in history:
            history.append(p)
            chars -= len(p.text)
    if stats_nz.series(question):
        for p in dict.fromkeys(candidates):
            if (
                p.kind == stats_nz.KIND
                and day(p.available) <= end
                and p not in initial.values()
                and len(p.text) <= chars
            ):
                history.append(p)
                chars -= len(p.text)
    for p in statcan_accounts.selected(candidates, question, end, chars):
        if not any(
            p.edition == old.edition and p.locator == old.locator and p.text in old.text
            for old in initial.values()
        ):
            history.append(p)
            chars -= len(p.text)
    for p in statcan_cpi.selected(candidates, initial, question, end, chars):
        history.append(p)
        chars -= len(p.text)
    if statcan_labour.relevant(question):
        for p in statcan_labour.cover_evidence(candidates, end, question):
            if p not in initial.values() and p not in history and len(p.text) <= chars:
                history.append(p)
                chars -= len(p.text)
    # An employment headline can disagree with the revisions or the household
    # survey. An MPC vote alone leaves out the evidence on domestic inflation.
    from . import publisher_search

    for chosen in publisher_search.macro_context(
        candidates, question, cutoff, initial, chars
    ):
        history.append(chosen)
        chars -= len(chosen.text)
    from . import issuer_events

    wants_comparables = bool(issuer_events.COMPARABLE.search(question))
    # Prefer the named reporter's actual operating bridge and transaction terms
    # over another generic lead from the same crowded news release.
    for p in dict.fromkeys(candidates):
        if (
            p.kind == "sec_current_report"
            and day(p.available) <= end
            and len(p.text) <= chars
            and p not in initial.values()
            and (
                (
                    issuer_events.PAYOUT.search(question)
                    and issuer_events.PAYOUT_TERM.search(p.text)
                    and re.search(r"\$\s*\d", p.text)
                )
                or (
                    issuer_events.NII.search(question)
                    and (
                        " interest reconciliation " in p.locator
                        or " average yields " in p.locator
                    )
                )
                or (
                    issuer_events.NII.search(question)
                    and re.search(
                        r"\bnet interest income (?:of|was|totaled|reached) \$\s*\d",
                        p.text,
                        re.IGNORECASE,
                    )
                )
                or " quarterly outlook " in p.locator
                or " operating volumes " in p.locator
                or " segment table " in p.locator
                or " segment discussion " in p.locator
                or (
                    " attributed rationale " in p.locator
                    and issuer_events.DEAL.search(question)
                )
                or (
                    " credit performance " in p.locator
                    and issuer_events.credit_results(question)
                )
                or " guidance table " in p.locator
                and re.search(
                    r"\b(?:guidance|revenue outlook|sales outlook)\b",
                    question,
                    re.IGNORECASE,
                )
                or (
                    issuer_events.LIQUIDITY.search(question)
                    and issuer_events.CASH_FLOW.search(p.text)
                )
                or (
                    " retail table " in p.locator
                    and re.search(
                        r"\b(?:average ticket|customer transactions?)\b",
                        question,
                        re.IGNORECASE,
                    )
                )
                or (
                    wants_comparables
                    and (
                        " retail table " in p.locator
                        or issuer_events.COMPARABLE.search(p.text)
                        or p.locator.startswith("EX-")
                        and re.match(
                            r"^\*\s*(?:will not include|excludes?|does not include)\b",
                            p.text,
                            re.IGNORECASE,
                        )
                    )
                )
                or (
                    " inventory table " in p.locator
                    and re.search(
                        r"\b(?:inventor(?:y|ies)|dealer stocks?)\b",
                        question,
                        re.IGNORECASE,
                    )
                )
                or (
                    " table " in p.locator
                    and re.search(r"\bvolume\b", question, re.IGNORECASE)
                    and re.search(r"\b(?:price|pricing)\b", question, re.IGNORECASE)
                    and re.search(r"\bvolume\b", p.text, re.IGNORECASE)
                    and re.search(r"\bprice\b", p.text, re.IGNORECASE)
                    and re.search(r"\borganic sales\b", p.text, re.IGNORECASE)
                )
                or re.search(
                    r"statements? of (?:operations|earnings|income)|number of transactions|synergies|shares for each|expected to close|operating income margin|expects a comparable|revenue is expected|segment (?:sales|operating income)|adjusted operating (?:profit|income)",
                    p.text,
                    re.IGNORECASE,
                )
            )
        ):
            history.append(p)
            chars -= len(p.text)
    for p in membership_context(initial, candidates, question, end, chars):
        if p not in history:
            history.append(p)
            chars -= len(p.text)
    from . import duty_schedule

    if duty_schedule.TOPIC.search(question):
        schedule = dict.fromkeys(
            p
            for p in candidates
            if p.locator == duty_schedule.LOCATOR and day(p.available) <= end
        )
        for p in sorted(
            schedule,
            key=lambda p: (p.available, len(tokens(p.text) & tokens(question))),
            reverse=True,
        ):
            if p not in initial.values() and len(p.text) <= chars:
                history.append(p)
                chars -= len(p.text)
    if ownership.TOPIC.search(question):
        missing = [
            p
            for p in dict.fromkeys(candidates)
            if p.kind == ownership.KIND
            and day(p.available) <= end
            and p not in initial.values()
        ]
        # Keep a named owner's same-filing tranches together when they fit.
        # This is still a sample and does not establish a period total.
        chosen = ownership.named_trades(
            [
                p
                for p in dict.fromkeys(candidates)
                if p.kind == ownership.KIND and day(p.available) <= end
            ],
            question,
        )
        additions = [p for p in missing if p in chosen]
        needed = sum(len(p.text) for p in additions)
        if additions and needed <= chars:
            history.extend(additions)
            chars -= needed
            missing = [p for p in missing if p not in chosen]
        for p in ownership.supplement_order(missing, question):
            if len(p.text) <= chars - budget // 2:
                history.append(p)
                chars -= len(p.text)
                if len(history) == 3 or chars <= budget // 2:
                    break
    for passage in cma_documents.operative_passages(
        candidates, question, cutoff, chars
    ):
        if passage not in initial.values():
            history.append(passage)
            chars -= len(passage.text)
    for passage in cma_documents.decision_context(
        candidates, question, cutoff, [*initial.values(), *history], chars
    ):
        history.append(passage)
        chars -= len(passage.text)
    if cma_documents.is_case(question):
        for p in candidates:
            if (
                cma_documents.release_paragraph(p, cutoff)
                and len(p.text) <= chars
                and not any(
                    p.edition == s.edition and p.text in s.text
                    for s in [*initial.values(), *history]
                )
            ):
                history.append(p)
                chars -= len(p.text)
    if policy_documents.relevant(question):
        for p in policy_documents.excerpts(candidates, end):
            if len(p.text) <= chars and p not in initial.values():
                history.append(p)
                chars -= len(p.text)
    if federal_register.search_term(question):
        for p in federal_register.scoped_duties(candidates, question, end, chars):
            if p not in initial.values():
                history.append(p)
                chars -= len(p.text)
        unseen = (p for p in candidates if p not in initial.values())
        for p in trade_fact_sheets.operative(unseen, question, end, min(chars, 750)):
            history.append(p)
            chars -= len(p.text)
        pending = federal_register.deferred_duty(candidates, question, end, chars)
        if (
            pending is not None
            and pending not in initial.values()
            and pending not in history
        ):
            history.append(pending)
            chars -= len(pending.text)
    angles = financial_angles(question)
    publishers = [
        p
        for p in initial.values()
        if p.kind == "publisher_pdf" and day(p.available) <= end
    ]
    if not publishers:
        return {f"P{i}": p for i, p in enumerate(history, 1)}
    # Prefer the edition represented most often among selected passages; break ties by original rank.
    counts = Counter(p.edition for p in publishers)
    editions = sorted(counts, key=lambda u: -counts[u])[:2]
    selected = set(initial.values())
    pool = [
        p
        for p in candidates
        if p.edition in editions
        and p not in selected
        and p.kind == "publisher_pdf"
        and day(p.available) <= end
        and urlsplit(p.url).scheme == "https"
        and urlsplit(p.url).hostname
    ]
    long_filing = len({(p.edition, p.locator) for p in pool}) >= 18
    direct = (
        missing_formula_rows(
            publishers,
            pool,
            question,
            min(
                1400
                if re.search(
                    r"dividend payout|payout ratio|cash dividends paid",
                    question,
                    re.IGNORECASE,
                )
                else 800,
                chars,
            ),
        )
        if long_filing
        else []
    )
    chars -= sum(len(p.text) for p in direct)
    sales_rows = [
        p
        for p in release_tables.final_sales_rows(
            candidates, editions, question, end, chars
        )
        if p not in selected
    ]
    direct.extend(sales_rows)
    chars -= sum(len(p.text) for p in sales_rows)
    table_rows = [
        p
        for p in release_tables.contribution_rows(
            candidates, editions, question, end, chars
        )
        if p not in selected
    ]
    direct.extend(table_rows)
    chars -= sum(len(p.text) for p in table_rows)
    duties = federal_register.duty_evidence(pool, question, end, chars)
    direct.extend(duties)
    chars -= sum(len(p.text) for p in duties)
    # Look for a reported comparator and its qualifications within the ordinary budget.
    # Book equity is neither liquidation proceeds nor the priority of a claim.
    if re.search(
        r"\b(?:liquidat\w*|insolven\w*|bankrupt\w*|break.up value|net asset value|book value)\b",
        question,
        re.IGNORECASE,
    ):
        measure = re.compile(
            r"\b(?:(?:tangible )?book value per (?:common )?share|TBVPS|BVPS|net asset value per share)\b",
            re.IGNORECASE,
        )
        peers = [
            p
            for p in pool
            if measure.search(p.text) and len(p.text) <= chars and p not in direct
        ]

        def proximity(p):
            return min(
                (
                    m.start()
                    for h in measure.finditer(p.text)
                    if (
                        m := re.search(
                            r"[$£€¥]\s*\d",
                            re.split(r"[.;]\s+", p.text[h.end() : h.end() + 150])[0],
                        )
                    )
                ),
                default=151,
            )

        def anchored(p):
            # Prefer a period in the same clause to a bare value in a table of comparatives.
            return any(
                re.search(
                    r"\b(?:quarter|month|year|ending|ended|as of|20\d\d)\b",
                    re.split(r"[$£€¥]", context)[0],
                    re.IGNORECASE,
                )
                and re.search(r"[$£€¥]\s*\d", context)
                for match in measure.finditer(p.text)
                for context in [
                    re.split(r"[.;]\s+", p.text[match.end() : match.end() + 150])[0]
                ]
            )

        best = min(peers, key=lambda p: (not anchored(p), proximity(p)), default=None)
        if best is not None and proximity(best) < 151:
            direct.append(best)
            chars -= len(best.text)
    disclosures = disclosure_rows(pool, question, chars if not angles else chars // 3)
    direct.extend(disclosures)
    chars -= sum(len(p.text) for p in disclosures)
    pool = [p for p in pool if p not in direct]
    if long_filing:
        for family, intent in INTENTS.items():
            if intent.search(question):
                angles.append(
                    {
                        "income": "consolidated statements of income earnings revenue net sales operating income cost of sales",
                        "balance": "consolidated balance sheets current assets liabilities equity inventories receivables",
                        "cash": "consolidated statements of cash flows operating investing financing activities additions property equipment",
                    }[family]
                    + " "
                    + question
                )
    if angles and chars > 0:
        direct.extend(
            select(pool, angles, cutoff, limit=2 * len(angles), chars=chars).values()
        )
    if long_filing:
        # Use the remainder of the same context budget for original passages. A correctly
        # identified statement page may have its denominator or explanatory text in another chunk.
        left = budget - sum(len(p.text) for p in [*history, *direct])
        if left >= 160:
            concepts = [
                (
                    r"dividend payout",
                    "dividends paid cash dividends common shareholders net income attributable",
                ),
                (
                    r"return on assets",
                    "total assets consolidated balance sheet net income net earnings",
                ),
                (
                    r"inventory turnover",
                    "inventories beginning ending inventory cost of goods sold cost of sales",
                ),
                (
                    r"geograph|international markets",
                    "geographic segments countries regions United States international operations",
                ),
                (
                    r"retain|retention",
                    "retention renewal attrition customer members recurring",
                ),
            ]
            questions = [
                q
                for trigger, q in concepts
                if re.search(trigger, question, re.IGNORECASE)
            ] + [question]
            visible = [*publishers, *direct]
            remaining = [
                p
                for p in pool
                if p not in direct
                and not any(p.text in v.text for v in visible if v.locator == p.locator)
            ]
            direct.extend(
                select(remaining, questions, cutoff, limit=6, chars=left).values()
            )
    return {f"P{i}": p for i, p in enumerate([*history, *direct], 1)}
