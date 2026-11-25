"""Search U.S. trade-policy notices and read the dated GPO edition nominated by the index."""

import json
import re
from datetime import timedelta
from http.client import HTTPException
from io import BytesIO
from urllib.parse import urlencode

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from scripts.disney_hulu_case import CaseError, read_saved_file
from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes

from .evidence import clean, day, digest, pdf_passages

INDEX = "https://www.federalregister.gov/api/v1/documents.json"
NUMBER = re.compile(r"(?:\d{4}-\d{4,6}|[A-Z]\d{1,3}-\d+)")
ACTION = re.compile(
    r"\btariffs?\b|\bimport dut(?:y|ies)\b|\bexport (?:controls?|restrictions?)\b|\bsanctions?\b",
    re.IGNORECASE,
)
US = re.compile(
    r"\b(?:U\.?S|(?i:United States|American|Trump|Biden|Washington|Commerce Department|OFAC))\b",
)
SUBJECT = re.compile(
    r"\b(?:alumini?um|steel|automobiles?|automotive|vehicles?|semiconductors?|chips?|"
    r"rare earths?|copper|lumber|pharmaceuticals?|solar|oil|energy|"
    r"reciprocal|de minimis|advanced computing|China|Russia|Iran|Canada|Mexico)\b",
    re.IGNORECASE,
)


def search_term(question):
    action = ACTION.search(question)
    if not action or not US.search(question):
        return None
    subjects = list(dict.fromkeys(s.casefold() for s in SUBJECT.findall(question)))
    if not subjects:
        return None
    term = action[0].casefold()
    if re.fullmatch(r"tariffs?|import dut(?:y|ies)", term):
        term = "tariff" if "reciprocal" in subjects else "imports"
    return " ".join([term, *subjects[:3]])


def edition_url(published, number):
    day(published)
    if not isinstance(number, str) or not NUMBER.fullmatch(number):
        raise ValueError("Invalid Federal Register document number")
    return f"https://www.govinfo.gov/content/pkg/FR-{published}/pdf/{number}.pdf"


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
            raw = pdf_http(url, max_bytes=4_000_000)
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
