"""Find contemporary White House tariff explanations in the dated Internet Archive index."""

import calendar
import gzip
import json
import re
import zlib
from base64 import b32encode
from datetime import datetime, timedelta
from hashlib import sha1
from html.parser import HTMLParser
from http.client import HTTPException
from io import BytesIO
from urllib.parse import urlencode, urlsplit

from scripts.disney_hulu_case import CaseError, read_saved_file
from scripts.focused_archive import anchored
from scripts.run_checkpoint import publish
from scripts.temporal_web import PublicHttp, article, doc

from . import federal_register
from .evidence import archived_passages, day, digest, publisher_bytes, tokens

HOST = "www.whitehouse.gov"
HEALTH = "Archived White House trade fact sheets"
LOCATOR = "archived fact sheet"
ACTION_LOCATOR = "archived presidential action"
READER_VERSION = 2
INDEX = "https://web.archive.org/cdx/search/cdx?"
FIELDS = ["timestamp", "original", "digest"]
POLICY = re.compile(
    r"\b(?:tariffs?|trade|imports?|dut(?:y|ies)|de minimis)\b", re.IGNORECASE
)
OPERATIVE = re.compile(
    r"\b(?:tariffs?|dut(?:y|ies)|exempt\w*|exclu\w*|quotas?|de minimis)\b",
    re.IGNORECASE,
)
PROVISION = re.compile(
    r"\d(?:\.\d+)?\s*%|\b(?:percent|duty[- ]free|tripling|doubling|"
    r"not subject to|(?:are|is|remain|remains|will be) (?:exempt|excluded)|"
    r"(?:does|do|will) not apply|takes? effect on|effective (?:as of|from|on))\b",
    re.IGNORECASE,
)
COUNTRIES = {"china", "canada", "mexico", "iran", "russia"}
COUNTRY_IMPORTS = re.compile(r"\b(?:imports?|goods|products) from\b", re.IGNORECASE)
MONTH = re.compile(
    r"\b(" + "|".join(calendar.month_name[1:]) + r") (20\d\d)\b", re.IGNORECASE
)
PATH = re.compile(
    r"/(?:briefing-room/statements-releases/(20\d\d/\d\d/\d\d)|fact-sheets/(20\d\d/\d\d))/(fact-sheet-[a-z0-9-]+)/?"
)
ACTION_PATH = re.compile(
    r"/(?:briefing-room/presidential-actions/(20\d\d/\d\d/\d\d)|presidential-actions/(20\d\d/\d\d))/([a-z0-9-]+)/?"
)
CALENDAR_DAY = re.compile(
    r"\b(?:" + "|".join(calendar.month_name[1:]) + r")\s+\d{1,2}\b", re.IGNORECASE
)
EFFECTIVE = re.compile(
    r"\b(?:effective|on or after|no later than|takes? effect)\b", re.IGNORECASE
)
ARCHIVE_ERRORS = (OSError, HTTPException, EOFError, ValueError, TypeError, zlib.error)
MAX_HTML = 1_500_000


def fetch(url, *, max_bytes):
    if url.startswith(INDEX):
        return PublicHttp()(url, max_bytes=max_bytes)
    if not re.fullmatch(
        r"https://web\.archive\.org/web/\d{14}id_/https://www\.whitehouse\.gov/[a-z0-9/-]+",
        url,
    ):
        raise ValueError("Unexpected White House capture address")
    # Some CDX hashes describe the stored gzip stream. Retain both representations
    # until the index has authenticated one; the shared HTML reader decompresses early.
    return publisher_bytes(url, max_bytes=max_bytes, accept="text/html")


def has_provision(text, version=READER_VERSION):
    return PROVISION.search(text) or (
        version >= 2 and re.search(r"\btariff[- ]free\b", text, re.IGNORECASE)
    )


def subjects(text, version=READER_VERSION):
    text = re.sub(r"\b(?:Chinese|Chinas)\b", "China", text, flags=re.IGNORECASE)
    text = re.sub(r"\bCanadian\b", "Canada", text, flags=re.IGNORECASE)
    text = re.sub(r"\bMexican\b", "Mexico", text, flags=re.IGNORECASE)
    tags = {
        m[0]
        .casefold()
        .rstrip("s")
        .replace("aluminium", "aluminum")
        .replace("chip", "semiconductor")
        for m in federal_register.SUBJECT.finditer(text)
    }
    return tags if version >= 2 else tags - {"auto part"}


def in_scope(sentence, wanted, version=READER_VERSION):
    found = subjects(sentence, version)
    if found & (wanted - COUNTRIES or wanted):
        return True
    # A question can ask for a general levy on several countries and then a
    # product exception. Preserve the general rate without borrowing rates from
    # another sector in the same release.
    return bool(
        len(wanted & COUNTRIES) >= 2
        and found & wanted
        and found <= COUNTRIES
        and COUNTRY_IMPORTS.search(sentence)
    )


def months(question, end):
    first = end.replace(day=1)
    explicit = [
        datetime.strptime(f"{name} {year}", "%B %Y").date()
        for name, year in MONTH.findall(question)
    ]
    return list(
        dict.fromkeys(
            [
                *(d for d in reversed(explicit) if d <= end),
                first,
                (first - timedelta(days=1)).replace(day=1),
            ]
        )
    )[:2]


def capture_identity(stamp, origin, cutoff):
    if (
        not isinstance(stamp, str)
        or not re.fullmatch(r"\d{14}", stamp)
        or not isinstance(origin, str)
    ):
        return None
    try:
        captured = datetime.strptime(stamp, "%Y%m%d%H%M%S").date()
        url = urlsplit(origin)
        path = PATH.fullmatch(url.path) or ACTION_PATH.fullmatch(url.path)
        if (
            captured > cutoff
            or not path
            or url.query
            or url.fragment
            or origin != "https://" + HOST + url.path
        ):
            return None
        published = day((path[1] or path[2] + "/01").replace("/", "-"))
        if published > captured:
            return None
    except ValueError:
        return None
    return captured, path[3].replace("-", " ")


def nominations(question, end, month, http, errors, *, action=False):
    wanted = subjects(question)
    month_path = month.strftime("%Y/%m")
    entries = {}
    # Both site layouts were in use in January 2025.
    layouts = []
    if month.strftime("%Y-%m") <= "2025-01":
        layouts.append(
            "briefing-room/presidential-actions"
            if action
            else "briefing-room/statements-releases"
        )
    if month.strftime("%Y-%m") >= "2025-01":
        layouts.append("presidential-actions" if action else "fact-sheets")
    for layout in layouts:
        path = f"/{layout}/{month_path}/"
        params = [
            ("url", HOST + path + "*"),
            ("from", month.strftime("%Y%m%d")),
            ("to", end.strftime("%Y%m%d") + "235959"),
            ("fl", ",".join(FIELDS)),
            ("filter", "statuscode:200"),
            ("filter", "mimetype:text/html"),
            ("collapse", "urlkey"),
            ("limit", "750"),
            ("output", "json"),
        ]
        try:
            rows = json.loads(http(INDEX + urlencode(params), max_bytes=700_000))
            if rows == []:
                continue
            if not isinstance(rows, list) or rows[0] != FIELDS:
                raise ValueError("Unexpected archive index columns")
        except ARCHIVE_ERRORS as exc:
            errors[path] = getattr(exc, "code", type(exc).__name__)
            continue
        for row in rows[1:751]:
            if not isinstance(row, list) or len(row) != 3:
                continue
            stamp, origin, checksum = row
            identity = capture_identity(stamp, origin, end)
            if (
                not identity
                or not origin.startswith("https://" + HOST + path)
                or not isinstance(checksum, str)
                or not re.fullmatch("[A-Z2-7]{32}", checksum)
            ):
                continue
            _, title = identity
            tags = subjects(title)
            if action and (not POLICY.search(title) or not (tags & wanted)):
                continue
            if not POLICY.search(title) and not (tags & wanted):
                continue
            if not (tags & wanted) and not (
                tokens(question) & tokens(title) & {"tariff", "duties", "reciprocal"}
            ):
                continue
            rank = (
                len(tags & wanted),
                -len(tags - wanted),
                len(tokens(question) & tokens(title)),
                stamp,
            )
            entries[stamp, origin, checksum] = rank
    return sorted(entries, key=lambda item: (entries[item], item[1]), reverse=True)


class Canonical(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = set()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "link" and "canonical" in (a.get("rel") or "").lower().split():
            self.urls.add(a.get("href"))
        if tag == "meta" and a.get("property") == "og:url":
            self.urls.add(a.get("content"))


def read_capture(question, cutoff, row, raw, *, version=READER_VERSION):
    if type(version) is not int or version not in {1, READER_VERSION}:
        raise ValueError("Unknown White House source reader version")
    stamp, origin, checksum = row
    identity = capture_identity(stamp, origin, day(cutoff))
    if not identity or len(raw) > MAX_HTML:
        raise ValueError("Invalid or oversized capture")
    body = raw
    if raw.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=BytesIO(raw)) as stream:
            body = stream.read(MAX_HTML + 1)
    if len(body) > MAX_HTML or not any(
        b32encode(sha1(payload, usedforsecurity=False).digest()).decode() == checksum
        for payload in (raw, body)
    ):
        raise ValueError("Archive response differs from its dated index entry")
    canonical = Canonical()
    canonical.feed(body.decode("utf-8", errors="replace"))
    if not canonical.urls or any(
        not u or u.rstrip("/") != origin.rstrip("/") for u in canonical.urls
    ):
        raise ValueError("Archived fact sheet has a different canonical address")
    title, blocks = article(body)
    action = bool(ACTION_PATH.fullmatch(urlsplit(origin).path))
    if action:
        if (
            version == 1
            or not POLICY.search(title)
            or not any(
                re.search(
                    r"\b(?:a proclamation|hereby proclaim|hereby ordered)\b",
                    block,
                    re.IGNORECASE,
                )
                for block in blocks
            )
        ):
            raise ValueError("Expected an original presidential action on trade")
    elif not re.match(r"Fact Sheet\s*:", title, re.IGNORECASE) or not blocks:
        raise ValueError("Expected an archived White House fact sheet")
    wanted = subjects(question, version)
    edition = f"https://web.archive.org/web/{stamp}/{origin}"
    source = doc(
        title,
        edition,
        str(identity[0]),
        "wayback",
        {
            "capture": stamp,
            "original_url": origin,
            "original_sha256": digest(raw),
            "locator": ACTION_LOCATOR if action else LOCATOR,
        },
        blocks,
    )
    scored = []
    boundary = r"(?<!\b[A-Z]\.)(?<=[.!?])\s+(?=[A-Z(])"
    if version >= 2:
        boundary += r"|(?<=:)\s+(?=\(\d{1,2}\)\s+[A-Z])"
    for block in blocks:
        # Keep the complete operative sentence. Avoid dividing U.S. or U.K. qualifiers.
        for sentence in re.split(boundary, block):
            found = subjects(sentence, version)
            if (
                len(sentence) > 750
                or not in_scope(sentence, wanted, version)
                or not OPERATIVE.search(sentence)
                or not has_provision(sentence, version)
            ):
                continue
            rank = (
                bool(
                    action
                    and EFFECTIVE.search(sentence)
                    and CALENDAR_DAY.search(sentence)
                ),
                len(found & wanted),
                len(tokens(sentence) & tokens(question)),
                -len(sentence),
            )
            scored.append((rank, sentence))
    excerpts = [anchored(source, s) for _, s in sorted(scored, reverse=True)[:4]]
    return archived_passages(
        {"request": {"max_date": cutoff}, "sources": excerpts}, cutoff
    )


def search(question, cutoff, http, directory=None):
    if not federal_register.search_term(question):
        return [], [], {}
    end, errors, found, originals = day(cutoff), {}, [], []

    def read(row):
        stamp, origin, _ = row
        try:
            raw = http(
                f"https://web.archive.org/web/{stamp}id_/{origin}", max_bytes=MAX_HTML
            )
            rows = read_capture(question, cutoff, row, raw)
        except ARCHIVE_ERRORS as exc:
            errors[origin] = getattr(exc, "code", type(exc).__name__)
            return
        if rows:
            checksum = digest(raw)
            if directory is not None:
                directory.mkdir(parents=True, exist_ok=True)
                publish(directory / f"fact-sheet-{checksum}.bin", raw)
            originals.append([*row, checksum])
            found.extend(rows)

    # The briefing can give the rate and exemptions while the signed instrument sets the date.
    timing = re.search(
        r"\b(?:decision|proclamation|order)\b", question, re.IGNORECASE
    ) and re.search(
        r"\b(?:when|effective dates?|start dates?|timing)\b", question, re.IGNORECASE
    )
    remaining = 2 if timing else 3
    periods = months(question, end)
    for month in periods:
        selected = nominations(question, end, month, http, errors)[: min(2, remaining)]
        for row in selected:
            read(row)
        remaining -= len(selected)
        if found or remaining == 0:
            break
    if timing and not any(
        EFFECTIVE.search(p.text) and CALENDAR_DAY.search(p.text) for p in found
    ):
        for month in periods:
            legal = nominations(question, end, month, http, errors, action=True)
            if legal:
                read(legal[0])
                break
    return list(dict.fromkeys(found)), originals, errors


def verify_originals(passages, health, cutoff, directory):
    actual = {p for p in passages if p.locator in {LOCATOR, ACTION_LOCATOR}}
    expected = set()
    for entry in health:
        if entry.get("source") != HEALTH:
            continue
        for row in entry["originals"]:
            if not isinstance(row, list) or len(row) != 4:
                raise CaseError("Invalid archived fact sheet receipt")
            checksum = row[-1]
            if (
                directory is None
                or not isinstance(checksum, str)
                or not re.fullmatch("[a-f0-9]{64}", checksum)
            ):
                raise CaseError("Missing archived fact sheet source")
            raw = read_saved_file(directory / f"fact-sheet-{checksum}.bin")
            if digest(raw) != checksum:
                raise CaseError("Archived fact sheet bytes changed")
            checked = read_capture(
                entry["question"],
                cutoff,
                row[:3],
                raw,
                version=entry.get("reader_version", 1),
            )
            if not checked:
                raise CaseError("Archived fact sheet has no eligible excerpts")
            expected.update(checked)
    if actual != expected:
        raise CaseError(
            "Archived fact sheet excerpts differ from their dated originals"
        )


def operative(passages, question, cutoff, chars):
    rows = []
    for p in passages:
        stamp, sep, origin = p.edition.removeprefix(
            "https://web.archive.org/web/"
        ).partition("/")
        if not (
            p.kind == "wayback"
            and p.publisher == HOST
            and p.edition.startswith("https://web.archive.org/web/")
            and sep
            and p.url.startswith(p.edition + "#:~:text=")
            and capture_identity(stamp, origin, cutoff)
            and p.available.replace("-", "") == stamp[:8]
        ):
            continue
        if (
            OPERATIVE.search(p.text)
            and has_provision(p.text)
            and in_scope(p.text, subjects(question))
        ):
            rows.append(p)
    ranked = sorted(
        set(rows),
        key=lambda p: (
            -int(
                p.locator == ACTION_LOCATOR
                and EFFECTIVE.search(p.text) is not None
                and CALENDAR_DAY.search(p.text) is not None
            ),
            -len(subjects(p.text) & subjects(question)),
            -len(tokens(question) & tokens(p.text)),
            -int(p.available.replace("-", "")),
            len(p.text),
            p.url,
        ),
    )
    result = []
    for p in ranked:
        if len(p.text) <= chars:
            result.append(p)
            chars -= len(p.text)
            if len(result) == 3:
                break
    return result
