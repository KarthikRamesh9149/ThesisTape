"""Search U.S. trade-policy notices and read the dated GPO edition nominated by the index."""

import json
import re
from dataclasses import replace
from datetime import datetime, timedelta
from http.client import HTTPException
from io import BytesIO
from urllib.parse import urlencode

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from scripts.disney_hulu_case import CaseError, read_saved_file
from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes

from .evidence import clean, day, digest, pdf_passages, tokens

INDEX = "https://www.federalregister.gov/api/v1/documents.json"
NUMBER = re.compile(r"(?:\d{4}-\d{4,6}|[A-Z]\d{1,3}-\d+)")
ACTION = re.compile(
    r"\btariffs?\b|\b(?:import|customs|ad valorem) dut(?:y|ies)\b|"
    r"\bexport (?:controls?|restrictions?)\b|\bsanctions?\b",
    re.IGNORECASE,
)
ADDITIONAL_DUTY = re.compile(r"\badditional dut(?:y|ies)\b", re.IGNORECASE)
US = re.compile(
    r"\b(?:U\.?S|(?i:United States|American|Trump|Biden|Washington|Commerce Department|OFAC))\b",
)
SUBJECT = re.compile(
    r"\b(?:alumini?um|steel|automobiles?|automotive|auto parts|vehicles?|semiconductors?|chips?|"
    r"rare earths?|copper|lumber|pharmaceuticals?|solar|oil|energy|"
    r"reciprocal|de minimis|advanced computing|China|Russia|Iran|Canada|Mexico)\b",
    re.IGNORECASE,
)


def search_term(question):
    action = ACTION.search(question)
    if action is None and re.search(
        r"\b(?:imports?|imported|importers?|customs)\b", question, re.IGNORECASE
    ):
        action = ADDITIONAL_DUTY.search(question)
    if not action or not US.search(question):
        return None
    subjects = list(dict.fromkeys(s.casefold() for s in SUBJECT.findall(question)))
    if not subjects:
        return None
    term = action[0].casefold()
    if re.fullmatch(
        r"tariffs?|(?:additional|ad valorem|customs|import) dut(?:y|ies)", term
    ):
        term = "tariff" if "reciprocal" in subjects else "imports"
    return " ".join([term, *subjects[:3]])


def edition_url(published, number):
    day(published)
    if not isinstance(number, str) or not NUMBER.fullmatch(number):
        raise ValueError("Invalid Federal Register document number")
    return f"https://www.govinfo.gov/content/pkg/FR-{published}/pdf/{number}.pdf"


PRESIDENTIAL_ACTION = re.compile(
    r"https://web\.archive\.org/web/(\d{14})/https://www\.whitehouse\.gov/"
    r"(?:briefing-room/)?presidential-actions/(20\d\d/\d\d)(?:/(\d\d))?/[a-z0-9-]+/?"
)
REVIEW_DECISION = re.compile(
    r"\b(?:determine|decide|consider|assess|evaluate) whether\b", re.IGNORECASE
)


def deferred_duty(passages, question, cutoff, chars):
    """Retain one original decision clause when a duty on the requested product is contingent."""
    from .trade_fact_sheets import COUNTRIES, OPERATIVE, subjects

    products = subjects(question) - COUNTRIES - {"reciprocal", "de minimis"}
    if not products:
        return None
    ranked = []
    for passage in passages:
        match = PRESIDENTIAL_ACTION.fullmatch(passage.edition)
        if not (
            match
            and passage.kind == "wayback"
            and passage.publisher == "www.whitehouse.gov"
            and (
                passage.url == passage.edition
                or passage.url.startswith(passage.edition + "#:~:text=")
            )
            and len(passage.text) <= chars
        ):
            continue
        try:
            stamp = datetime.strptime(match[1], "%Y%m%d%H%M%S").date()
            earliest = day(match[2].replace("/", "-") + "-" + (match[3] or "01"))
            if not (earliest <= stamp == day(passage.available) <= cutoff):
                continue
        except ValueError:
            continue
        for sentence in re.split(
            r"(?<!\b[A-Z]\.)(?<=[.!?])\s+(?=[A-Z(])", passage.text
        ):
            decision = REVIEW_DECISION.search(sentence)
            if decision is None:
                continue
            clause = sentence[decision.end() :].split(";")[0]
            if OPERATIVE.search(clause) and subjects(clause) & products:
                ranked.append((len(tokens(question) & tokens(sentence)), passage))
    if ranked:
        return min(
            ranked,
            key=lambda pair: (
                -pair[0],
                -day(pair[1].available).toordinal(),
                pair[1].url,
                pair[1].text,
            ),
        )[1]
    return None


def passages(raw, published, number, cutoff):
    date = day(published)
    if date > day(cutoff):
        raise ValueError("Federal Register issue postdates cutoff")
    url = edition_url(published, number)
    pdf = PdfReader(BytesIO(raw))
    if not (1 <= len(pdf.pages) <= 100):
        raise ValueError("Invalid or oversized Federal Register document")
    heading = clean(pdf.pages[0].extract_text() or "")[:400]
    label = f"{date:%A}, {date:%B} {date.day}, {date.year}"
    if "Federal Register" not in heading or label not in heading:
        raise ValueError("GPO masthead differs from the indexed issue date")
    tail = " ".join(clean(p.extract_text() or "") for p in pdf.pages[-3:])
    tail = tail.translate(str.maketrans({"–": "-", "—": "-", "−": "-"}))
    if not re.search(
        r"FR Doc\.\s+" + re.escape(number) + r"\s+Filed\b", tail, re.IGNORECASE
    ):
        raise ValueError("GPO printed document number differs from index")
    # A granule can contain portions of adjacent notices printed on the same page.
    # Cite the issue page; the PDF reader also checks creation and modification dates.
    edition = {
        "id": number,
        "title": f"Federal Register issue of {published}",
        "date": published,
        "available": published,
        "zone": "America/New_York",
        "publisher": "U.S. Government Publishing Office",
        "url": url,
        "sha256": digest(raw),
    }
    return pdf_passages(edition, raw)


ARCHIVED_DOCUMENT = re.compile(
    r"https://web\.archive\.org/web/(?P<stamp>\d{14})/"
    r"https?://(?:www\.)?federalregister\.gov/documents/"
    r"(?P<year>\d{4})/(?P<month>\d{2})/(?P<day>\d{2})/"
    r"(?P<number>[A-Za-z0-9-]+)(?:/[A-Za-z0-9-]+)?/?"
)
MAX_GPO_BYTES = 18_000_000


def archived_documents(leads, question, cutoff, directory, pdf_http):
    """Use a dated archive URL to identify a notice, then read the independently verified GPO original."""
    end = day(cutoff)
    wanted = tokens(question)
    ranked = {}
    for lead in leads:
        if lead.kind != "wayback" or day(lead.available) > end:
            continue
        m = ARCHIVED_DOCUMENT.fullmatch(lead.edition)
        if not m:
            continue
        published = "-".join(m[k] for k in ("year", "month", "day"))
        number = m["number"]
        try:
            url = edition_url(published, number)
            capture = m["stamp"][:8]
            if capture != lead.available.replace("-", "") or day(published) > end:
                continue
        except ValueError:
            continue
        score = len(wanted & tokens(lead.title)) * 3 + len(wanted & tokens(lead.text))
        key = (published, number, url)
        ranked[key] = max(ranked.get(key, 0), score)
    found, errors = [], {}
    for (published, number, url), _ in sorted(
        ranked.items(), key=lambda p: (-p[1], p[0])
    )[:2]:
        receipt = directory / f"federal-register-lead-{published}-{number}.json"
        if receipt.exists():
            saved = json.loads(read_saved_file(receipt))
            checksum = saved.get("sha256", "")
            if saved.get("url") != url or not re.fullmatch(r"[0-9a-f]{64}", checksum):
                raise CaseError("Invalid archived Federal Register lead receipt")
            raw = read_saved_file(directory / (checksum + ".pdf"))
            if digest(raw) != checksum:
                raise CaseError("Archived Federal Register original changed")
            found.extend(passages(raw, published, number, cutoff))
            continue
        try:
            raw = pdf_http(url, max_bytes=MAX_GPO_BYTES)
            if len(raw) > MAX_GPO_BYTES:
                raise ValueError("Oversized archived Federal Register original")
            verified = passages(raw, published, number, cutoff)
        except (OSError, HTTPException, ValueError, TypeError, PyPdfError) as exc:
            errors[number] = getattr(exc, "code", type(exc).__name__)
            continue
        checksum = digest(raw)
        publish(directory / (checksum + ".pdf"), raw)
        publish(receipt, json_bytes({"url": url, "sha256": checksum}))
        found.extend(verified)
    return found, errors


def search(question, cutoff, directory, index_http, pdf_http):
    term = search_term(question)
    if term is None:
        return [], {}
    end = day(cutoff)
    params = {
        "conditions[term]": term,
        "conditions[publication_date][gte]": str(end - timedelta(days=180)),
        "conditions[publication_date][lte]": cutoff,
        "order": "relevance",
        "per_page": 5,
    }
    source = INDEX + "?" + urlencode(params)
    tag = digest(json_bytes([source, "gpo-pdf/1"]))
    manifest = directory / f"federal-register-{tag}.json"

    def restore(entries):
        result = []
        for published, number, expected in entries:
            if not re.fullmatch(r"[0-9a-f]{64}", expected):
                raise CaseError("Invalid Federal Register cache entry")
            raw = read_saved_file(directory / (expected + ".pdf"))
            if digest(raw) != expected:
                raise CaseError("Federal Register text file changed")
            result.extend(passages(raw, published, number, cutoff))
        return result

    if manifest.exists():
        saved = json.loads(read_saved_file(manifest))
        if saved["source"] != source:
            raise CaseError("Federal Register search receipt differs from request")
        return restore(saved["entries"]), {}
    entries, result, errors = [], [], {}
    data = json.loads(index_http(source, max_bytes=400_000))
    seen = set()
    matches = data["results"][:5]
    # Combine the most pertinent notice with the most recent eligible follow-up.
    # The index proposes IDs only. Every exposed field comes from the printed edition.
    ranked = matches[:1] + sorted(
        matches[1:], key=lambda r: str(r.get("publication_date")), reverse=True
    )
    for item in ranked:
        published, number = (
            item.get("publication_date", ""),
            item.get("document_number", ""),
        )
        try:
            url = edition_url(published, number)
            if (
                url in seen
                or day(published) > end
                or day(published) < end - timedelta(days=180)
                or item.get("pdf_url") != url
            ):
                continue
            seen.add(url)
            raw = pdf_http(url, max_bytes=MAX_GPO_BYTES)
            excerpts = passages(raw, published, number, cutoff)
            if not excerpts:
                continue
            obj = digest(raw)
            publish(directory / (obj + ".pdf"), raw)
            entries.append([published, number, obj])
            result.extend(excerpts)
            if len(entries) == 2:
                break
        except (OSError, HTTPException, ValueError, TypeError, PyPdfError) as exc:
            errors[f"federal_register_{len(seen)}"] = getattr(
                exc, "code", type(exc).__name__
            )
    if entries and not errors:
        publish(manifest, json_bytes({"source": source, "entries": entries}))
    return result, errors


PRODUCT_RATE = re.compile(
    r"\s*:\s*(?:increase|raise|maintain|reduce|lower|retain)(?:\s+the)?"
    r"\s+(?:rate|duty|tariff)\s+(?:to|at|from)\s+\d+(?:\.\d+)?\s*(?:percent|%)"
    r"(?:\s+(?:to\s+\d+(?:\.\d+)?\s*(?:percent|%)|in\s+20\d{2})){0,2}",
    re.IGNORECASE,
)
TARIFF_CELL = re.compile(r"\b\d{4}\.\d{2}\.\d{2}\b")
CELL_RATE_YEAR = re.compile(r"\b\d+(?:\.\d+)?%\s+20\d{2}\b")
EFFECTIVE = re.compile(
    r"\b(?:increases?|changes?|modifications?|duties|rates?|tariffs?)\s+in\s+20\d{2}"
    r"(?:\s+and\s+20\d{2})?\s+(?:shall |will |would |should )?be effective\s+(?:on\s+)?"
    r"[A-Z][a-z]+\s+\d{1,2}\b(?:,?\s+20\d{2}|\s+of the corresponding year)?",
    re.IGNORECASE,
)


COMMENT_INVITATION = re.compile(
    r"\b(?:interested (?:persons|parties) are invited to comment on|"
    r"(?:seeks?|requests?|invites?) (?:public )?comments? on the following)\s*:",
    re.IGNORECASE,
)


def comment_topics(eligible, editions, limit):
    """Keep the printed invitation and its qualified topics together within the relevant notice."""
    examples = set()
    for p in eligible:
        if p.edition not in editions:
            continue
        # The source-validated plain reading order retains qualifiers preceding each bullet.
        view = p.page_views[0] if p.page_views else p.text
        for m in COMMENT_INVITATION.finditer(view):
            prior = view[max(0, m.start() - 350) : m.start()]
            if not re.search(r"\btariff|\bimport dut|\bduties", prior, re.IGNORECASE):
                continue
            context = list(re.finditer(r"\bWith respect to\b", prior, re.IGNORECASE))
            start = (
                m.start() - len(prior) + context[-1].start() if context else m.start()
            )
            following = view[m.end() :]
            new_topic = re.search(
                r"(?<=\.)\s+(?:With respect to the (?:exclusion|exemption) process|"
                r"[A-Z]\. [A-Z][a-z]|BILLING CODE)\b",
                following,
            )
            end = m.end() + (new_topic.start() if new_topic else len(following))
            text = view[start : min(end, start + min(1550, limit))]
            # Preserve whole topics, without cutting off a limitation mid-sentence.
            if not text.endswith("."):
                boundaries = list(
                    re.finditer(r"[.]\s+(?:(?:[D•●]|[-–])\s+|With respect to)", text)
                )
                if not boundaries:
                    continue
                text = text[: boundaries[-1].start() + 1]
            if len(text) >= 90:
                examples.add(replace(p, text=text))
    return (
        max(examples, key=lambda p: (len(p.text), p.available, p.url, p.text))
        if examples
        else None
    )


def scoped_duties(pool, question, cutoff, chars):
    """Bind the product to its own directive or printed HTS row, and the row year to its schedule."""
    wanted = {m[0].casefold().rstrip("s") for m in SUBJECT.finditer(question)}
    wanted -= {"china", "united state", "canada", "iran", "mexico", "russia"}
    if not wanted:
        return []
    groups = {}
    eligible = []
    for p in pool:
        if (
            p.kind != "publisher_pdf"
            or day(p.available) > cutoff
            or not p.edition.startswith("https://www.govinfo.gov/content/pkg/FR-")
        ):
            continue
        eligible.append(p)
        for subject in SUBJECT.finditer(p.text):
            if subject[0].casefold().rstrip("s") not in wanted:
                continue
            tail = p.text[subject.end() : subject.end() + 220]
            directive = PRODUCT_RATE.match(tail)
            row = CELL_RATE_YEAR.search(tail)
            if directive:
                kind, end = "directive", directive.end()
            elif (
                row
                and len(TARIFF_CELL.findall(tail[: row.start()])) == 1
                and not SUBJECT.search(tail[: row.start()])
                and "%" not in tail[: row.start()]
            ):
                kind, end = "row", row.end()
            else:
                continue
            text = p.text[subject.start() : subject.end() + end]
            excerpt = replace(p, text=text)
            key = (p.available, p.edition, -len(text), p.locator)
            if kind not in groups or key > groups[kind][0]:
                groups[kind] = (key, excerpt)
    chosen = []
    for kind in ("directive", "row"):
        if kind in groups:
            p = groups[kind][1]
            if len(p.text) <= chars:
                chosen.append(p)
                chars -= len(p.text)
    if chosen and re.search(
        r"\b(?:when|effective|takes? effect|start date)\b", question, re.IGNORECASE
    ):
        editions = {p.edition for p in chosen}
        years = set(re.findall(r"\b20\d{2}\b", " ".join(p.text for p in chosen)))
        candidates = set()
        for p in eligible:
            if p.edition not in editions:
                continue
            for match in EFFECTIVE.finditer(p.text):
                if years & set(re.findall(r"\b20\d{2}\b", match[0])):
                    candidates.add(replace(p, text=match[0]))
        if candidates:
            p = max(
                candidates,
                key=lambda x: (
                    x.text.rstrip().endswith("corresponding year"),
                    -len(x.text),
                    x.text,
                    x.url,
                ),
            )
            if len(p.text) <= chars:
                chosen.append(p)
                chars -= len(p.text)
    if chosen and re.search(r"\bcomments?\b", question, re.IGNORECASE):
        topics = comment_topics(eligible, {p.edition for p in chosen}, chars)
        if topics is not None:
            chosen.append(topics)
    return chosen


def duty_evidence(pool, question, cutoff, chars):
    """Find a printed tariff rate and its scope in the nominated issue of the Register."""
    if not search_term(question) or not re.search(
        r"tariffs?|import dut(?:y|ies)", question, re.IGNORECASE
    ):
        return []
    subjects = {s.casefold() for s in SUBJECT.findall(question)}
    ranked = []
    for passage in pool:
        if (
            passage.kind != "publisher_pdf"
            or day(passage.available) > cutoff
            or not passage.edition.startswith("https://www.govinfo.gov/content/pkg/FR-")
            or len(passage.text) > chars
        ):
            continue
        body = passage.text.casefold()
        if not re.search(r"\bdut(?:y|ies)\b", body) or not re.search(
            r"\b\d+(?:\.\d+)?\s*(?:%|percent\b)", body
        ):
            continue
        scope = len(subjects & {s.casefold() for s in SUBJECT.findall(body)})
        legal = sum(
            s in body
            for s in (
                "applicable",
                "ad valorem",
                "subheading",
                "entered",
                "articles",
                "derivative",
                "additional duty",
            )
        )
        ranked.append((passage.available, scope, legal, passage.locator, passage))
    return [max(ranked, key=lambda row: row[:4])[-1]] if ranked else []
