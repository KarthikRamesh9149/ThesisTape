"""Management commentary from the original quarterly report in the dated EDGAR index."""

import re
from datetime import date, datetime
from xml.etree import ElementTree

from evaluations.financegym_v2.evidence import archived_passages, select
from scripts.focused_archive import anchored
from scripts.sol_baseline import fingerprint
from scripts.temporal_web import checked_doc, doc

MANAGEMENT = re.compile(
    r"^(?:item\s+2\s*[.\-–—:]*\s*)?management.s discussion and analysis", re.IGNORECASE
)
NEXT = re.compile(
    r"^(?:item\s+3\b|quantitative and qualitative disclosures (?:about|regarding) market risk)",
    re.IGNORECASE,
)
ANALYSIS = re.compile(
    r"\b(?:why|drove|driv(?:e|es|en|ers?)|outlook|risks?|impli(?:es|cations)|contribut\w*|impact\w*|influenc\w*|affect\w*|explain|reasons?|demand|headwinds?|mix|segments?|products?|performance|say about|management)\b",
    re.IGNORECASE,
)
QUARTER = re.compile(
    r"\b(?:quarter|three[ -]months?|(?:12|13|14|twelve|thirteen|fourteen)[ -]weeks?)\b",
    re.IGNORECASE,
)
CUMULATIVE = re.compile(
    r"\b(?:year[ -]to[ -]date|first half|first (?:two|three|four) quarters|(?:six|nine|twelve|6|9|12)[ -]months?|(?:twenty[ -](?:four|six)|thirty[ -](?:six|nine)|24|26|36|39|52|53)[ -]weeks?|fiscal year ended)\b",
    re.IGNORECASE,
)
PERIOD_HEADING = re.compile(
    r"^(?:(?:results (?:for|of)|for|during) (?:the )?)?(?:three|six|nine|twelve|first|second|third|fourth|[0-9]+)[ -]",
    re.IGNORECASE,
)
BLOCKS = {"div", "p", "li", "h1", "h2", "h3", "h4"}
SKIP = {"table", "header", "hidden", "script", "style", "head", "template", "noscript"}


def locator(proof):
    name = proof.get("primary_document", "")
    if proof.get("form") not in {"10-Q", "10-Q/A"} or not re.fullmatch(
        r"[A-Za-z0-9][\w.-]{0,160}\.html?", name, re.IGNORECASE
    ):
        return None
    if not re.fullmatch(r"[1-9]\d{0,9}", proof["cik"]) or not re.fullmatch(
        r"\d{10}-\d{2}-\d{6}", proof["accession"]
    ):
        return None
    return f"https://www.sec.gov/Archives/edgar/data/{proof['cik']}/{proof['accession'].replace('-', '')}/{name}"


def verified_blocks(raw, cik, form, end):
    if re.search(rb"<!ENTITY\s", raw, re.IGNORECASE):
        raise ValueError("Unexpected entity declaration in filing")
    try:
        root = ElementTree.fromstring(
            re.sub(rb"(?is)<script\b[^>]*>.*?</script\s*>", b"", raw)
        )
    except ElementTree.ParseError as exc:
        raise ValueError("Expected an inline XBRL filing") from exc
    fields = {}
    for node in root.findall(".//{http://www.xbrl.org/2013/inlineXBRL}nonNumeric"):
        name = node.get("name", "")
        if name in {
            "dei:EntityCentralIndexKey",
            "dei:DocumentPeriodEndDate",
            "dei:DocumentType",
        }:
            fields.setdefault(name, set()).add(
                " ".join("".join(node.itertext()).split())
            )
    period = fields.get("dei:DocumentPeriodEndDate", set())
    if (
        len(period) != 1
        or fields.get("dei:EntityCentralIndexKey") != {cik.zfill(10)}
        or fields.get("dei:DocumentType") != {form}
    ):
        raise ValueError("Primary document differs from the registered issuer or form")
    value = period.pop()
    try:
        reported = date.fromisoformat(value)
    except ValueError:
        reported = datetime.strptime(value, "%B %d, %Y").date()
    if str(reported) != end:
        raise ValueError(
            "Primary document differs from the registered reporting period"
        )
    body = root.find(".//{*}body")
    if body is None:
        return ()

    # Exclude tables and hidden inline metadata before extracting visible paragraphs.
    # Retain tails because a hidden annotation may occur in the middle of a sentence.
    def strip(parent):
        prev = None
        for child in list(parent):
            style = child.get("style", "").replace(" ", "").lower()
            if (
                child.tag.rsplit("}", 1)[-1].lower() in SKIP
                or child.get("aria-hidden") == "true"
                or "display:none" in style
                or "visibility:hidden" in style
            ):
                if prev is None:
                    parent.text = (parent.text or "") + (child.tail or "")
                else:
                    prev.tail = (prev.tail or "") + (child.tail or "")
                parent.remove(child)
            else:
                strip(child)
                prev = child

    strip(body)
    rows = []

    def walk(node):
        if node.tag.rsplit("}", 1)[-1].lower() in BLOCKS and not any(
            child.tag.rsplit("}", 1)[-1].lower() in BLOCKS for child in node
        ):
            value = " ".join("".join(node.itertext()).split())
            if value:
                rows.append(value)
        else:
            for child in node:
                walk(child)

    walk(body)
    starts = [i for i, s in enumerate(rows) if len(s) < 160 and MANAGEMENT.search(s)]
    if not starts:
        return ()
    result = []
    in_cumulative_section = False
    for paragraph in rows[starts[-1] + 1 :]:
        if len(paragraph) < 140 and NEXT.search(paragraph):
            break
        quarter = bool(QUARTER.search(paragraph))
        cumulative = bool(CUMULATIVE.search(paragraph))
        if (
            PERIOD_HEADING.match(paragraph)
            and len(paragraph) < 145
            and (quarter or cumulative)
        ):
            in_cumulative_section = cumulative and not quarter
            continue
        if (cumulative or in_cumulative_section) and not quarter:
            continue
        if 65 <= len(paragraph) <= 2250:
            result.append(paragraph)
    return tuple(dict.fromkeys(result))


def evidence(filing, http, query, question, cutoff, filing_terms=""):
    proof = filing["proof"]
    url = locator(proof)
    if not url or filing["available"] > cutoff:
        return []
    # Validate the XBRL accession proof and its cutoff before opening the original.
    checked_doc(filing, cutoff)
    raw = http(url, max_bytes=16_000_000)
    blocks = verified_blocks(raw, proof["cik"], proof["form"], proof["reported_end"])
    if not blocks:
        return []
    source = checked_doc(
        doc(
            filing["title"],
            url,
            filing["available"],
            "sec_filing",
            {
                "accession": proof["accession"],
                "cik": proof["cik"],
                "filed": filing["available"],
                "original_sha256": fingerprint(raw),
                "locator": f"Management’s Discussion and Analysis, period ended {proof['reported_end']}",
            },
            list(blocks),
        ),
        cutoff,
    )
    spans = [anchored(source, block) for block in blocks]
    candidates = archived_passages(
        {"request": {"max_date": cutoff}, "sources": spans}, cutoff
    )
    ranked = select(candidates, [query, question], cutoff, limit=5, chars=5500)
    # A request can name several measures that the company reconciles in one
    # paragraph. Preserve the strongest such excerpt alongside topical results.
    labels = {
        part.strip().casefold()
        for part in re.split(r"[;,]", filing_terms)
        if 2 <= len(part.split()) <= 7
        and not re.search(r"\b(?:form|exhibit)\b", part, re.IGNORECASE)
    }
    matched = [
        (sum(label in p.text.casefold() for label in labels), p)
        for p in candidates
        if re.search(r"\d", p.text)
    ]
    best = max((count for count, _ in matched), default=0)
    reconciled = [p for count, p in matched if count == best and count >= 2][:2]
    return list(dict.fromkeys([*reconciled, *ranked.values()]))
