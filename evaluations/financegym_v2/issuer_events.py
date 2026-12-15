"""Bounded SEC discovery for earnings and transaction announcements in linked 8-K exhibits."""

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
from .evidence import Passage, clean, day, digest, tokens

KIND = "sec_current_report"
SOURCE = "SEC 8-K announcement"
EARNINGS = re.compile(
    r"\b(?:earnings(?!\s+per\s+share)|comparable sales|financial results|(?:[a-z]+[ -]quarter|Q[1-4]|quarterly).{0,64}(?:revenue|profit|sales|margin|performance|EPS)|(?:revenue|sales|profit|margin).{0,64}(?:quarter|Q[1-4]|FY\d{2,4}|guidance))\b",
    re.IGNORECASE,
)
DEAL = re.compile(
    r"\b(?:merger|acquir\w*|acquisition|business combination|exchange ratio|all.stock|buyout)\b",
    re.IGNORECASE,
)
FILENAME = re.compile(r"[A-Za-z0-9_][\w.-]{0,150}\.html?", re.IGNORECASE | re.ASCII)
FIELDS = (
    "accessionNumber",
    "form",
    "filingDate",
    "acceptanceDateTime",
    "primaryDocument",
    "items",
)
CUE = re.compile(
    r"\b(?:(?:news|media|press|earnings) release|financial results|quarter\w* results)\b",
    re.IGNORECASE,
)
PRESENTATION = re.compile(
    r"\b(?:earnings|results) (?:conference call|call|presentation|slides)\b",
    re.IGNORECASE,
)
STOCK = re.compile(r"\b(?:inventor(?:y|ies)|dealer stocks?)\b", re.IGNORECASE)
INLINE_STYLE = {"b", "strong", "i", "em", "span", "font", "u"}


PAYOUT = re.compile(
    r"\b(?:capital[- ]returns?|return(?:ing)? capital|share (?:repurchases?|buybacks?)|buybacks?|dividends?)\b",
    re.IGNORECASE,
)
PAYOUT_TERM = re.compile(r"\b(?:repurchas\w*|buybacks?|dividends?)\b", re.IGNORECASE)


OPERATING_VIEW = re.compile(
    r"\b(?:upgrad(?:e[ds]?|ing)|downgrad(?:e[ds]?|ing)|price targets?|(?:buy|sell|hold|equity|stock) ratings?|analysts?)\b",
    re.IGNORECASE,
)
BUSINESS_TREND = re.compile(
    r"\b(?:demand|shipments?|revenue|sales|margins?|growth|profitability|orders?|market share|earnings)\b",
    re.IGNORECASE,
)
LOSS_REPORT = re.compile(
    r"\b(?:credit (?:costs?|loss(?:es)?)|charge[- ]offs?|delinquenc(?:y|ies)|loan loss(?:es)?)\b",
    re.IGNORECASE,
)


def credit_results(question):
    return bool(
        LOSS_REPORT.search(question)
        and re.search(
            r"\b(?:results|earnings|Q[1-4]|quarter|quarterly|segment)\b",
            question,
            re.IGNORECASE,
        )
    )


def operating_results(question, *, version=18):
    """An earnings description can name a segment result without the word earnings."""
    if not re.search(r"\b(?:Q[1-4]|quarter(?:ly)?|results)\b", question, re.IGNORECASE):
        return False
    return bool(
        re.search(
            r"\b(?:results|loss(?:es)?|EBIT(?:DA)?|profits?|revenue[s]?|sales|margins?|bookings|cash flows?|deliveries|unit costs?)\b",
            question,
            re.IGNORECASE,
        )
        or version >= 18
        and re.search(r"\b(?:order backlog|home closings)\b", question, re.IGNORECASE)
    )


LIQUIDITY = re.compile(
    r"\b(?:liquidity|cash burn|operating cash|cash (?:needs?|use|runway|flow)|debt service|"
    r"operating needs?|cash (?:outflows?|consumption)|equity (?:offering|issuance)|financing needs?)\b",
    re.IGNORECASE,
)
CASH_FLOW = re.compile(
    r"\b(?:net )?cash (?:provided by|used in|from|used for|generated (?:by|from))"
    r" (?:operating activities|operations)\b",
    re.IGNORECASE,
)


def analyst_fundamentals(question):
    """An analyst action on operating trends also needs the latest dated business results."""
    return bool(OPERATING_VIEW.search(question) and BUSINESS_TREND.search(question))


def relevant(question):
    return bool(
        EARNINGS.search(question)
        or operating_results(question)
        or credit_results(question)
        or analyst_fundamentals(question)
        or LIQUIDITY.search(question)
        or DEAL.search(question)
        or PAYOUT.search(question)
        or NII.search(question)
    )


def identity(row, cutoff):
    cik, acc, form, filed, accepted, name, _ = row
    if not (
        re.fullmatch(r"[1-9]\d{0,9}", cik)
        and ownership.ACCESSION.fullmatch(acc)
        and form in ("8-K", "8-K/A")
        and FILENAME.fullmatch(name)
    ):
        raise ValueError("Invalid filing identity")
    timestamp = datetime.fromisoformat(accepted)
    if timestamp.tzinfo is None:
        raise ValueError("Undated SEC acceptance")
    published = max(day(filed), timestamp.astimezone(UTC).date())
    if not day(cutoff) - timedelta(days=105) <= day(filed) <= published <= day(cutoff):
        raise ValueError("Ineligible current report")
    return ownership.ARCHIVES + cik + "/" + acc.replace(
        "-", ""
    ) + "/", published.isoformat()


def recent(raw, cik, cutoff, question):
    data = json.loads(raw)
    if str(data["cik"]).lstrip("0") != cik:
        raise ValueError("Wrong issuer")
    return _rank(_eligible(data["filings"]["recent"], cik, cutoff, question), question)


def _eligible(rec, cik, cutoff, question):
    found = []
    for values in zip(*(rec[k] for k in FIELDS), strict=True):
        row = [cik, *values]
        if row[2] not in ("8-K", "8-K/A") or row[3] > cutoff:
            continue
        items = {field.strip() for field in row[-1].split(",")}
        earnings = "2.02" in items and (
            EARNINGS.search(question)
            or operating_results(question)
            or credit_results(question)
            or NII.search(question)
            or PAYOUT.search(question)
            or analyst_fundamentals(question)
            or LIQUIDITY.search(question)
        )
        deal = DEAL.search(question) and ({"8.01", "1.01"} & items)
        if not (earnings or deal):
            continue
        try:
            identity(row, cutoff)
        except ValueError:
            continue
        found.append(row)
    return found


def _rank(rows, question):
    unique = {row[1]: row for row in reversed(rows)}
    ranked = sorted(unique.values(), key=lambda r: (r[3], r[4], r[1]), reverse=True)
    if not DEAL.search(question):
        return ranked[:1]
    # Recent procedural notices often bury the definitive agreement. Keep
    # the latest one within the same bounded set and preserve recency order.
    picked = ranked[:3]
    agreement = next(
        (row for row in ranked if "1.01" in {s.strip() for s in row[-1].split(",")}),
        None,
    )
    if agreement and agreement not in picked:
        picked[-1] = agreement
    return picked


def _dated_rows(raw, cik, cutoff, question, http, status):
    """An active filer can fill the entire recent index after the research date."""
    rows = recent(raw, cik, cutoff, question)
    start = day(cutoff) - timedelta(days=550 if DEAL.search(question) else 105)
    prefix = f"CIK{int(cik):010d}"
    candidates = set()
    for entry in json.loads(raw)["filings"].get("files", []):
        try:
            name = entry["name"]
            first, last = day(entry["filingFrom"]), day(entry["filingTo"])
            if (
                re.fullmatch(prefix + r"-submissions-[0-9]{1,10}\.json", name)
                and first <= last
                and first <= day(cutoff)
                and last >= start
            ):
                candidates.add((last.isoformat(), name))
        except (KeyError, ValueError, TypeError):
            continue
    seen = set()
    for end, name in sorted(candidates, reverse=True):
        if (
            len(rows) == (3 if DEAL.search(question) else 1)
            and rows[-1][3] > end
            and (
                not DEAL.search(question)
                or any("1.01" in r[-1].split(",") for r in rows)
            )
        ):
            break
        if name in seen:
            continue
        if len(seen) >= 4:
            status["failures"][name] = "archive limit"
            break
        seen.add(name)
        try:
            archive = http(ownership.SUBMISSIONS + name, max_bytes=12_000_000)
            status.setdefault("archive_indices", {})[name] = digest(archive)
            dated = _eligible(json.loads(archive), cik, cutoff, question)
            rows = _rank(rows + dated, question)
        except (
            OSError,
            HTTPException,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
        ) as exc:
            if isinstance(exc, CaseError):
                raise
            status["failures"][name] = getattr(exc, "code", type(exc).__name__)
    return rows


class Contents(HTMLParser):
    """Parse same-folder links and compact operating tables in printed order."""

    def __init__(self, html):
        super().__init__()
        self.href = None
        self.tags = {}
        self.numbered = {}
        self.row_links = []
        self.cik = []
        self.identity_tag = False
        self.forms = []
        self.form_stack = []
        self.form_text = []
        self.invalid_form = False
        self.issuers = set()
        self.issuer_stack = []
        self.issuer_text = []
        self.invalid_issuer = False
        self.tables = []
        self.contexts = []
        self.context = ""
        self.current = None
        self.row = None
        self.depth = self.skip = 0
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if self.issuer_stack:
            self.invalid_issuer |= tag not in INLINE_STYLE
            self.issuer_stack.append(tag)
        elif (
            not self.skip
            and tag == "ix:nonnumeric"
            and attr.get("name") == "dei:EntityRegistrantName"
        ):
            self.invalid_issuer |= len(attrs) != len(attr) or "continuedat" in attr
            self.issuer_stack.append(tag)
            self.issuer_text = []
        if self.form_stack:
            # Only presentation wrappers may intervene in a signed form label.
            self.invalid_form |= tag not in INLINE_STYLE
            self.form_stack.append(tag)
        elif (
            not self.skip
            and tag == "ix:nonnumeric"
            and attr.get("name") == "dei:DocumentType"
        ):
            self.invalid_form |= len(attrs) != len(attr)
            self.form_stack.append(tag)
            self.form_text = []
        if tag in ("script", "style"):
            self.skip += 1
        if self.skip:
            return
        if tag == "ix:nonnumeric" and attr.get("name") == "dei:EntityCentralIndexKey":
            self.identity_tag = True
        if tag == "a":
            name = attr.get("href") or ""
            self.href = name if FILENAME.fullmatch(name) else None
            if self.row is not None:
                self.row_links.append(self.href)
            if self.href:
                self.tags.setdefault(self.href, []).append("")
        if tag == "table":
            self.depth += 1
            self.current = [] if self.depth == 1 else None
        if self.current is not None and tag == "tr":
            self.row = []
            self.row_links = []
        if self.row is not None and tag in ("td", "th", "br"):
            self.row.append(" ")

    def handle_endtag(self, tag):
        if self.issuer_stack:
            self.invalid_issuer |= self.issuer_stack.pop() != tag
            if not self.issuer_stack:
                self.issuers.add(clean("".join(self.issuer_text)))
        if self.form_stack:
            self.invalid_form |= self.form_stack.pop() != tag
            if not self.form_stack:
                self.forms.append(clean("".join(self.form_text)))
        if tag in ("script", "style"):
            self.skip = max(self.skip - 1, 0)
        if self.skip:
            return
        if tag == "ix:nonnumeric":
            self.identity_tag = False
        if tag == "a":
            self.href = None
        if tag == "tr" and self.row is not None and self.current is not None:
            line = clean("".join(self.row))
            # Some exhibit indexes link only the number. The description
            # must belong to that single link in that very same printed row.
            if len(self.row_links) == 1 and (link := self.row_links[0]):
                number = clean(self.tags[link][-1])
                if (
                    re.fullmatch(r"99\.\d{1,2}", number)
                    and line.startswith(number + " ")
                    and CUE.match(line[len(number) + 1 :])
                    and not re.search(r"\b99\.\d+\b", line[len(number) :])
                ):
                    self.numbered[link] = "EX-" + number
            if line:
                self.current.append(line)
            self.row = None
        if tag == "table":
            if self.depth == 1 and self.current:
                self.tables.append(self.current)
                self.contexts.append(clean(self.context))
            if self.depth == 1:
                self.context = ""
            self.current = self.row = None
            self.depth = max(self.depth - 1, 0)

    def handle_data(self, text):
        if self.skip:
            return
        if self.issuer_stack:
            self.issuer_text.append(text)
        if self.form_stack:
            self.form_text.append(text)
        if self.depth == 0:
            self.context = (self.context + " " + text)[-512:]
        if self.identity_tag and text.strip():
            self.cik.append(text.strip().lstrip("0"))
        if self.href:
            self.tags[self.href][-1] += text
        if self.row is not None:
            self.row.append(text)

    def matches(self, name, pattern, version):
        # An exhibit number and the description often link to the same file.
        # Preserve old receipt semantics, including the original text joining.
        labels = self.tags[name]
        if version < 5:
            labels = ["".join(labels)]
        return any(pattern.search(clean(label)) for label in labels)


_QUARTERLY_REPORT = re.compile(
    r"^(99\.\d{1,2}) [A-Za-z0-9 &.,'-]{1,96} Quarterly Financial Report$", re.IGNORECASE
)
_VOLUME_UNITS = "Volume (Thousands of Units); Revenue (Dollars in Millions); Revenue Per Unit (Dollars)"
_VOLUME_ROW = re.compile(
    r"([A-Za-z][A-Za-z '&-]{1,49}?) "
    + r" (?:% )?".join(
        [
            r"(?:\$ )?([1-9]\d{0,2}(?:,\d{3})*) (?:\$ )?([1-9]\d{0,2}(?:,\d{3})*) (?:\(\d+\)|\d+|—)"
        ]
        * 3
    )
    + r"(?: %)?"
)


def volume_question(question):
    from . import issuer_releases

    history = question.partition("?")[0]
    return bool(
        re.search(r"\bvolume[s]?\b", history, re.IGNORECASE)
        and re.search(r"\brevenue per unit\b", history, re.IGNORECASE)
        and len(list(issuer_releases.QUARTER.finditer(history))) == 1
        and len(
            re.findall(
                r"\b(?:Q[1-4]|(?:first|second|third|fourth)[ -](?:fiscal )?quarter)\b",
                history,
                re.IGNORECASE,
            )
        )
        == 1
    )


def _volume_row(rows, available, question=None):
    from . import issuer_releases

    if (
        len(rows) != 6
        or rows[0] != "VOLUME AND REVENUE (Unaudited)"
        or rows[1] != _VOLUME_UNITS
        or rows[3] != "Volume Revenue Revenue Per Unit"
    ):
        return None
    dates = [m[0] for m in issuer_releases.EDITION.finditer(rows[2])]
    if len(dates) != 2 or rows[2] != "Quarters Ended " + " and ".join(dates):
        return None
    try:
        current, prior = [
            datetime.strptime(label, "%B %d, %Y").date() for label in dates
        ]
        q = (current.month - 1) // 3 + 1
        if (
            current != issuer_releases.quarter_end(current.year, q)
            or prior != issuer_releases.quarter_end(current.year - 1, q)
            or not 0 <= (day(available) - current).days <= 105
            or rows[4] != " ".join([f"{current.year} {prior.year} % Change"] * 3)
        ):
            return None
    except ValueError:
        return None
    match = _VOLUME_ROW.fullmatch(rows[5])
    if (
        not match
        or match[1].casefold() in {"total", "other", "company"}
        or (
            question is not None
            and (
                not volume_question(question)
                or issuer_releases.quarter(question) != (current.year, q)
                or not re.search(
                    r"\b" + re.escape(match[1]) + r"\b",
                    question.partition("?")[0],
                    re.IGNORECASE,
                )
            )
        )
    ):
        return None
    return match.groups()


def volume_cells(p, question=None):
    if (
        p.get("kind") != KIND
        or p.get("publisher") != "SEC EDGAR"
        or " per-unit segment table " not in p.get("locator", "")
        or not p.get("url")
        or p.get("url") != p.get("edition")
        or not p.get("available")
    ):
        return None
    locator = re.fullmatch(
        r"EX-99\.\d{1,2} per-unit segment table · (\d{10}-\d{2}-\d{6})",
        p.get("locator", ""),
    )
    if not locator or not re.fullmatch(
        re.escape(ownership.ARCHIVES)
        + r"[1-9]\d{0,9}/"
        + locator[1].replace("-", "")
        + "/"
        + FILENAME.pattern,
        p["url"],
    ):
        return None
    return _volume_row(p["text"].split(" | "), p["available"], question)


def volume_sections(body, question, prose, available, core):
    from . import issuer_releases

    if not volume_question(question):
        return []
    headings = [
        s
        for s in prose[:6]
        if "results" in s.lower() and issuer_releases.QUARTER.search(s)
    ]
    if (
        len(headings) != 1
        or issuer_releases.quarter(headings[0]) != issuer_releases.quarter(question)
        or not core.intersection(tokens(headings[0]))
    ):
        return []
    found = []
    for rows in Contents(body).tables:
        if not 6 <= len(rows) <= 55 or rows[0] != "VOLUME AND REVENUE (Unaudited)":
            continue
        if any(
            re.search(
                r"\b(?:quarters?|months?|years?|year.to.date|volume|per unit|thousands?|millions?|billions?)\b|% change",
                r,
                re.IGNORECASE,
            )
            for r in rows[5:]
        ):
            continue
        for line in rows[5:]:
            items = [*rows[:5], line]
            if match := _volume_row(items, available, question):
                found.append((match[0], " | ".join(items)))
    if len(found) != 1:
        return []
    label, text = found[0]
    out = [(text, "per-unit segment table")]
    drivers = [
        line
        for line in prose
        if re.match(
            re.escape(label) + r" volume (?:increased|decreased|rose|fell)\b",
            line,
            re.IGNORECASE,
        )
        and len(line) <= 650
    ]
    if len(drivers) == 1:
        out.append((drivers[0], "segment discussion"))
    return out


def announcements(raw, row, question="", *, version=18):
    links, _ = _release_index(raw, row, question, version)
    return links


def _release_index(raw, row, question, version):
    body = raw.decode("utf-8", "replace")
    parser = Contents(body)
    if (
        set(parser.cik) != {row[0]}
        or "</body>" not in body.lower()
        or parser.invalid_form
        or parser.form_stack
        or set(parser.forms) != {row[2]}
    ):
        raise ValueError("Issuer or form on the 8-K differs from the filing index")
    releases = [name for name in parser.tags if parser.matches(name, CUE, version)]
    numbered = {}
    if version >= 18 and not releases:
        numbered = {
            name: number
            for name, number in parser.numbered.items()
            if len(parser.tags[name]) == 1
        }
        releases = list(numbered)
    if version >= 16 and volume_question(question):
        reports = [
            name
            for name in parser.tags
            if parser.matches(name, _QUARTERLY_REPORT, version) and name not in releases
        ]
        if len(reports) == 1:
            return releases[:1] + reports, numbered
    if version >= 4 and STOCK.search(question):
        decks = [
            name
            for name in parser.tags
            if parser.matches(name, PRESENTATION, version) and name not in releases
        ]
        if decks:
            return releases[:1] + decks[:1], numbered
    return releases[:2], numbered


def tables(body, question, *, version=5):
    """Keep entire short tables with titles, bases and comparison columns. Never infer a missing unit."""
    asked = set(tokens(question))
    bridge = version >= 5 and "volume" in asked and bool({"price", "pricing"} & asked)
    if re.search(r"traffic|ticket|comparable sales|footfall", question, re.IGNORECASE):
        asked.update({"transactions", "transaction", "comparable"})
    hits = []
    for rows in Contents(body).tables:
        if version >= 4:
            rows = [v for r in rows if (v := clean(r.replace("\u200b", " ")))]
        text = clean(" | ".join(rows))
        if not 2 <= len(rows) <= 14 or not 80 <= len(text) <= 1050:
            continue
        if not (
            re.search(r"\b(?:19|20)\d\d\b", text)
            and re.search(
                r"\d[.)\d]*\s*%|million|billion|shares|units", text, re.IGNORECASE
            )
        ):
            continue
        terms = tokens(text)
        score = len(asked & terms)
        if bridge and "volume" in terms and {"price", "pricing"} & terms:
            # Prefer the decomposition to another sales summary. Break ties
            # in favour of the table that also prints the requested result.
            score += 3 + int(
                bool(
                    "organic" in asked
                    and re.search(r"\borganic sales\b", text, re.IGNORECASE)
                )
            )
        if score >= 2:
            hits.append((-score, text))
    return [text for _, text in sorted(hits)[:2]]


GUIDANCE_QUERY = re.compile(r"\b(?:guidance|backlog)\b", re.IGNORECASE)
OPERATING_VOLUME = re.compile(
    r"\b(?:production and sales|sales and production|sales volumes?|home closings|"
    r"homes closed|order backlog|net orders|volume guidance)\b",
    re.IGNORECASE,
)
ANNUAL_UPDATE = re.compile(
    r"\b(?:Our |The )(?:(?:full[- ]year|fiscal(?: year)?) )?(20\d\d) guidance (?:has been|is) updated as follows:$",
    re.IGNORECASE,
)


def updated_guidance(body):
    """Keep the year and both columns when a release puts the date above the table."""
    content = Contents(body)
    for rows, context in zip(content.tables, content.contexts, strict=True):
        heading = ANNUAL_UPDATE.search(context)
        if not heading or not 2 <= len(rows) <= 16 or rows[0] != "Prior Current":
            continue
        block = " | ".join([heading[0], *rows])
        if len(block) <= 1050 and any(
            re.search(r"\d.*\bto\b.*\d", line) for line in rows[1:]
        ):
            yield block


def operating_volumes(content, prose, question):
    """Keep the consolidated heading and period columns alongside operating units."""
    if not OPERATING_VOLUME.search(question):
        return
    for rows, context in zip(content.tables, content.contexts, strict=True):
        if not 4 <= len(rows) <= 60 or not re.search(r"\b20\d\d\b", " ".join(rows[:3])):
            continue
        if rows[0] in {"HOMES CLOSED", "SALES ORDER BACKLOG", "NET SALES ORDERS"}:
            # Use the complete short table. Never promote the last regional
            # figure to a total by discarding its label or adjacent rows.
            table = clean(" | ".join(rows))
            if len(table) <= 1050 and re.fullmatch(
                r"Homes Value(?: Homes Value)+", rows[3]
            ):
                yield table
        elif context.endswith("SUMMARY OPERATING DATA"):
            for i in range(2, len(rows) - 2):
                metric = re.fullmatch(
                    r"([A-Za-z ]+) \((?:thousands|millions) of [a-z ]+\)", rows[i]
                )
                if not metric or not re.search(
                    rf"\b{re.escape(metric[1])}\b", question, re.IGNORECASE
                ):
                    continue
                if rows[i + 1].startswith("Production ") and rows[i + 2].startswith(
                    "Sales"
                ):
                    table = " | ".join(
                        ["SUMMARY OPERATING DATA", *rows[:2], *rows[i : i + 3]]
                    )
                    if len(table) <= 1050:
                        yield table
    for i, text in enumerate(prose):
        if (
            re.match(r"Consolidated sales volumes for the year 20\d\d\b", text)
            and len(text) <= 1050
        ):
            yield text
        if re.search(r"\bfiscal 20\d\d guidance as follows:$", text):
            group = [text]
            for bullet in prose[i + 1 : i + 7]:
                if not bullet.startswith(("•", "●")):
                    break
                group.append(bullet)
            if len(group) > 1 and len(" ".join(group)) <= 1050:
                yield " ".join(group)


def revenue_outlook(body, question):
    """Short fiscal-year columns are also dated guidance. Retain the entire table."""
    if not re.search(
        r"\b(?:guidance|revenue outlook|sales outlook)\b", question, re.IGNORECASE
    ):
        return []
    found = []
    for rows in Contents(body).tables:
        if not 2 <= len(rows) <= 14:
            continue
        header = rows[0]
        if (
            not re.search(r"\bFY\s*['’]?\d{2}(?:\d{2})?\b", header, re.IGNORECASE)
            or not re.search(r"\b(?:outlook|guidance)\b", header, re.IGNORECASE)
            or not re.search(r"\b(?:full year|quarter|Q[1-4])\b", header, re.IGNORECASE)
        ):
            continue
        if not any(
            re.match(r"^(?:total |net )?(?:sales|revenues?)\b", r, re.IGNORECASE)
            and re.search(
                r"[$€£]\s*\d[\d.,]*\s*(?:-|to|–)\s*[$€£]?\s*\d[\d.,]*\s+(?:thousand|million|billion)\b",
                r,
                re.IGNORECASE,
            )
            for r in rows[1:]
        ):
            continue
        text = clean(" | ".join(rows))
        if len(text) <= 1100:
            found.append(text)
    return list(dict.fromkeys(found))[:2]


def inventory_tables(body, core):
    """Keep a complete tabular comparison with its printed denominator, never a chart value list."""
    for rows in Contents(body).tables:
        text = clean(" | ".join(rows).replace("\u200b", " "))
        if not 90 <= len(text) <= 1150 or not STOCK.search(text):
            continue
        if not core.intersection(re.findall(r"[a-z]+", text.lower())):
            continue
        if not re.search(r"\b20\d\d\s+20\d\d\b", text) or not re.search(
            r"\d+(?:\.\d+)?%\s+\d+(?:\.\d+)?%", text
        ):
            continue
        if re.search(
            r"(?i)(?:percent(?:age)?|%) of (?:the )?(?:trailing|prior|last|past) .{1,40}?\bsales\b",
            text,
        ):
            yield text


COMPARABLE = re.compile(
    r"\b(?:same[ -](?:store|restaurant)|comparable(?: (?:store|restaurant))?) sales\b",
    re.IGNORECASE,
)


def retail_detail(body, prose, available):
    """Keep an embedded sales table together with its own period labels and exclusions."""
    for rows in Contents(body).tables:
        for i in range(1, len(rows) - 2):
            head = rows[i]
            match = re.match(
                r"^Selected Sales Data\s*(\(\d+\))?\s+", head, re.IGNORECASE
            )
            if not match or not re.fullmatch(
                r"(?:Three Months|(?:Thirteen|13) Weeks) Ended (?:Fiscal Year|(?:Six|Nine|Twelve) Months) Ended",
                rows[i - 1],
                re.IGNORECASE,
            ):
                continue
            # Keep both reporting bases. Never infer a change unit or backfill
            # a missing period from another table on the same page.
            cols = head[match.end() :].split("% Change")
            if len(cols) != 3 or cols[2] or cols[0].strip() != cols[1].strip():
                continue
            stamp = r"([A-Za-z]{3,9} \d{1,2}, 20\d\d)"
            dates = re.fullmatch(stamp + " " + stamp, cols[0].strip())
            if not dates:
                continue
            try:
                recent, previous = [
                    datetime.strptime(t, "%B %d, %Y").date() for t in dates.groups()
                ]
            except ValueError:
                continue
            if recent > day(available) or not 350 <= (recent - previous).days <= 380:
                continue
            volume, ticket = rows[i + 1 : i + 3]
            if not re.match(
                r"^Customer transactions \(in (?:millions|thousands)\) \d",
                volume,
                re.IGNORECASE,
            ):
                continue
            if not re.match(r"^Average ticket (?:[$€£] )?\d", ticket, re.IGNORECASE):
                continue
            if not all(
                len(re.findall(r"\b\d[\d,]*(?:\.\d+)?\b", s)) == 6
                for s in (volume, ticket)
            ):
                continue
            # Two complete rows form one original contiguous selection. The
            # footnote has to identify this section in the same exhibit.
            parts = rows[i - 1 : i + 3]
            if marker := match[1]:
                notes = [
                    s
                    for s in prose
                    if re.match(
                        re.escape(marker) + r"\s*Selected Sales Data\b",
                        s,
                        re.IGNORECASE,
                    )
                ]
                if len(notes) != 1 or len(notes[0]) > 350 or not notes[0].endswith("."):
                    continue
                parts.append(notes[0])
            text = clean(" | ".join(parts))
            if len(text) <= 1050:
                yield text


def comparable_sections(body, prose):
    """A quarterly label can precede a short rate table rather than occupy a cell."""
    content = Contents(body)
    for rows, context in zip(content.tables, content.contexts, strict=True):
        heading = re.search(COMPARABLE.pattern + r"\s*:\s*$", context, re.IGNORECASE)
        if not heading or not re.search(
            r"\b(?:Q[1-4]|(?:first|second|third|fourth) quarter)\s+(?:fiscal\s+)?20\d\d\b",
            context,
            re.IGNORECASE,
        ):
            continue
        if not 2 <= len(rows) <= 14 or not all(
            re.search(r"\d[.\d]*\)?\s*%", s) for s in rows
        ):
            continue
        table = clean(" | ".join([heading[0], *rows]))
        if len(table) > 1050:
            continue
        yield table, "table"
        # Keep the publisher's explicit exclusion as a separate passage.
        if "*" in table:
            notes = [
                s
                for s in prose
                if re.match(
                    r"^\*\s*(?:will not include|excludes?|does not include)\b",
                    s,
                    re.IGNORECASE,
                )
            ]
            if len(notes) == 1 and len(notes[0]) <= 500:
                yield notes[0], "release"


NII = re.compile(
    r"\b(?:net interest income|NII|interest[- ]earning assets|deposit costs?)\b",
    re.IGNORECASE,
)
_QTR = re.compile(r"\b(?:[1-4]Q(?:20)?\d\d|Q[1-4] (?:20)?\d\d)\b", re.IGNORECASE)
_REPORTED = re.compile(
    r"^Net interest income [-–—] reported\s+\$?\s*[\d,(]", re.IGNORECASE
)
_MANAGED = re.compile(r"^Net interest income [-–—] managed\b", re.IGNORECASE)


def bank_sections(body):
    """Preserve the printed basis bridge. Never splice together different tables or denominators."""
    seen = set()
    for rows in Contents(body).tables:
        rows = [v for r in rows if (v := clean(r.replace("\u200b", " ")))]
        if not 5 <= len(rows) <= 180:
            continue
        head = next(
            (i for i, r in enumerate(rows[:9]) if len(_QTR.findall(r)) >= 2), None
        )
        if head is None or not any(
            re.search(r"\bin (?:millions|thousands|billions)\b", r, re.IGNORECASE)
            for r in rows[: head + 1]
        ):
            continue
        headers = rows[: head + 1]
        for i, r in enumerate(rows[head + 1 :], head + 1):
            label = ""
            if _REPORTED.match(r):
                end = next(
                    (
                        n
                        for n in range(i + 1, min(len(rows), i + 5))
                        if _MANAGED.match(rows[n])
                    ),
                    None,
                )
                if end is None or not all(
                    re.search(r"adjustment", z, re.IGNORECASE)
                    for z in rows[i + 1 : end]
                ):
                    continue
                if (
                    end + 2 < len(rows)
                    and rows[end + 1].lower().startswith("less:")
                    and rows[end + 2]
                    .lower()
                    .startswith("net interest income excluding")
                ):
                    end += 2
                label = "interest reconciliation"
            elif re.fullmatch(r"average rates(?: \([a-z]\))?", r, re.IGNORECASE):
                end = next(
                    (
                        n
                        for n in range(i + 1, min(len(rows), i + 25))
                        if rows[n].lower().startswith("interest-bearing deposits ")
                    ),
                    None,
                )
                if (
                    end is None
                    or not any(
                        z.lower().startswith("total interest-earning assets ")
                        for z in rows[i + 1 : end]
                    )
                    or not any("%" in z for z in rows[i + 1 : end])
                ):
                    continue
                label = "average yields"
            else:
                continue
            text = clean(
                " | ".join(
                    [*headers, *(["…"] if i > head + 1 else []), *rows[i : end + 1]]
                )
            )
            if label not in seen and len(text) <= 1450:
                yield text, label
                seen.add(label)


def check_nii_basis(text, witnesses, passages):
    """Where the filing separates reported and managed NII, bind a reported amount to its row."""
    if not any(
        p.get("kind") == KIND and " interest reconciliation " in p.get("locator", "")
        for p in passages.values()
    ):
        return
    for match in re.finditer(
        r"\b(?:reported|GAAP)\s+(?:net interest income|NII)\b"
        r"(?:\s+(?:of|was|reached|totalled|totaled|stood|at|is|rose|fell|to|came|in|for|the|quarter))*"
        r"\s*\$?\s*\{\{(P\d+)\|\$?\s*([\d,.]+)(?:\s*(?:million|billion|thousand))?\}\}"
        r"(?:\s*(?:million|billion|thousand))?",
        text,
        re.IGNORECASE,
    ):
        if not re.search(r"\$|million|billion|thousand", match[0], re.IGNORECASE):
            continue
        pid, number = match.groups()
        rows = passages.get(pid, {}).get("text", "").split(" | ")
        if not any(
            _REPORTED.match(row)
            and re.search(r"(?<![\d,.])" + re.escape(number) + r"(?![\d,.])", row)
            and any(
                number in quote and quote in row for quote in witnesses.get(pid, ())
            )
            for row in rows
        ):
            raise ValueError(
                "Use the exact reported net interest income row and amount. Managed and ex-Markets figures use other bases."
            )


def chart_currency(p, literal, quotes):
    """Accept a chart scale only with the same metric, quoted row and ordered quarter labels."""
    if (
        p.get("kind") != KIND
        or " release " not in p.get("locator", "")
        or not re.fullmatch(r"\d{1,3}(?:,\d{3})+", literal)
    ):
        return None
    heading = re.compile(
        r"([A-Za-z ]{5,55}) \(\$ in (?:thousands|millions|billions)\)", re.IGNORECASE
    )
    for quote in quotes:
        header = heading.fullmatch(quote)
        if not header or p["text"].count(quote) != 1:
            continue
        label = header[1].strip()
        for source in quotes:
            row = re.fullmatch(
                r"((?:\d{1,3}(?:,\d{3})+ ){3,8})"
                + re.escape(label)
                + r"\b[^\d|$%]{0,90}?"
                r"((?:[1-4]Q\d\d ){2,7}[1-4]Q\d\d)",
                source,
                re.IGNORECASE,
            )
            if not row or p["text"].count(source) != 1:
                continue
            values = row[1].split()
            periods = [int(q[2:]) * 4 + int(q[0]) for q in row[2].split()]
            if (
                values.count(literal) == 1
                and len(periods) == len(values)
                and periods == list(range(periods[0], periods[0] + len(periods)))
                and (p["text"].split(source)[0][-1:] in ("", " "))
                and not re.search(r"\d{1,3}(?:,\d{3})+ $", p["text"].split(source)[0])
            ):
                return quote
    return None


def yield_basis(p, literal, quotes):
    """A rate inherits percent only within a printed average-rate series, never from the balance table."""
    if p.get("kind") != KIND or " average yields " not in p.get("locator", ""):
        return None
    rows = p["text"].split(" | ")
    start = next(
        (
            i
            for i, r in enumerate(rows)
            if re.fullmatch(r"average rates(?: \([a-z]\))?", r, re.IGNORECASE)
        ),
        None,
    )
    if start is None or not re.fullmatch(r"\d{1,3}\.\d{1,4}", literal):
        return None
    rates = rows[start + 1 :]
    first = next((r for r in rates if re.search(r"\d\.\d+\s*%", r)), None)
    if (
        first
        and len(first) <= 240
        and any(
            re.match(
                r"(?:Total interest-earning assets|Interest-bearing deposits|Loans)\s",
                row,
                re.IGNORECASE,
            )
            and literal in row.split()
            and any(literal in q and q in row for q in quotes)
            for row in rates
        )
    ):
        return first
    return None


def registrant(parent):
    record = Contents(parent.decode("utf-8", "replace"))
    if record.invalid_issuer or record.issuer_stack or len(record.issuers) != 1:
        return []
    return [next(iter(record.issuers)).encode("utf-8")]


FORWARD_REVENUE = re.compile(
    r"\b(?:growth|slow\w*|accelerat\w*|outlook|guidance|next quarter|(?:first|second|third|fourth) quarter)\b",
    re.IGNORECASE,
)
QUARTER_OUTLOOK = re.compile(
    r"\b(?:Q[1-4]|(?:first|second|third|fourth)[- ]quarter)\b.{0,55}\b(?:net |total |organic )?(?:sales|revenue)\s+(?:guidance|outlook)\b",
    re.IGNORECASE,
)


def revenue_signals(prose, question):
    """Keep short quarterly benchmarks that would lose out to annual commentary."""
    if not (
        FORWARD_REVENUE.search(question)
        and re.search(
            r"\b(?:sales|revenue|bookings|performance obligations?)\b",
            question,
            re.IGNORECASE,
        )
    ):
        return []
    found = []
    for paragraph in prose:
        if not 35 <= len(paragraph) <= 650 or not re.search(
            r"[$€£]\s*\d|\d\s*%", paragraph
        ):
            continue
        if re.search(
            r"safe harbor|actual results may differ|forward.looking statements",
            paragraph,
            re.IGNORECASE,
        ):
            continue
        if QUARTER_OUTLOOK.search(paragraph):
            found.append((0, paragraph))
        elif re.search(
            r"\b(?:bookings|remaining performance obligations?|crpo)\b",
            question,
            re.IGNORECASE,
        ) and re.search(
            r"\b(?:current remaining performance obligations?|crpo)\b",
            paragraph,
            re.IGNORECASE,
        ):
            found.append((1, paragraph))
    return list(
        dict.fromkeys(
            p for _, p in sorted(found, key=lambda item: (item[0], len(item[1])))
        )
    )[:3]


def additional_context(prose, question):
    """Include the parties' attributed claims and the requested credit exposure."""
    if DEAL.search(question):
        speakers = set()
        for text in prose:
            if not 90 <= len(text) <= 1550 or not re.search(
                r"\b(?:acquir\w+|merger|partner\w*|combin\w*|transaction|join\w*|together|customer\w*)\b",
                text,
                re.IGNORECASE,
            ):
                continue
            speaker = re.search(
                r"\b(?:said|says|commented|stated|added) ([A-Z][\w.'-]+(?: [A-Z][\w.'-]+){1,3})",
                text,
            )
            if (
                speaker
                and speaker[1] not in speakers
                and re.search(
                    r"\b(?:CEO|President|Chief Executive Officer|Chairman)\b",
                    text,
                    re.IGNORECASE,
                )
            ):
                yield text, "attributed rationale"
                speakers.add(speaker[1])
                if len(speakers) == 3:
                    break
    if credit_results(question):
        terms = tokens(question) - {
            "credit",
            "loss",
            "losses",
            "costs",
            "quarter",
            "results",
            "higher",
            "net",
            "quarterly",
        }
        relevant = [
            s
            for s in prose
            if 35 <= len(s) <= 1100
            and LOSS_REPORT.search(s)
            and re.search(r"[$%]|\d[\d,.]* (?:million|billion|basis points)", s)
            and not re.search(r"forward.looking statements?", s, re.IGNORECASE)
        ]
        for s in sorted(
            dict.fromkeys(relevant), key=lambda s: (-len(terms & tokens(s)), len(s))
        )[:4]:
            yield s, "credit performance"


BUSINESS_ROW = re.compile(
    r"\b(?:revenues?|sales|units?|traffic|ticket|bookings|EBIT(?:DA)?|operating (?:expenses?|income|profit|loss)|growth|margins?|deliveries|net credit losses|interest income|orders|transactions?)\b",
    re.IGNORECASE,
)
PERIOD_ROW = re.compile(r"\b(?:20\d\d|Q[1-4]['’]\d{2})\b")


def _segment_schedule(context, rows, following, question, prose, available):
    """A metric-first schedule must repeat the same named businesses and columns."""
    from . import issuer_releases

    caption = re.search(
        r"\bsegment (?:results|information|data|performance) "
        r"(\((?:dollars )?in (?:millions|billions|thousands)"
        r"(?:[,;] (?:except percentages|unaudited)){0,2}\))$",
        context,
        re.IGNORECASE,
    )
    if (
        not caption
        or not re.search(r"\b(?:margins?|profitability)\b", question, re.IGNORECASE)
        or not re.fullmatch(r"(?:three months|quarter) ended", rows[0], re.IGNORECASE)
        or len(rows) > 40
        or re.search(
            r"\b(?:20\d\d|(?:quarter|months?|year|weeks?) (?:ended|ending)|"
            r"millions?|thousands?|billions?|year.to.date)\b",
            " ".join(rows[2:]),
            re.IGNORECASE,
        )
    ):
        return None
    labels = [m[0] for m in issuer_releases.EDITION.finditer(rows[1])]
    if len(labels) != 2 or " ".join(labels) != rows[1]:
        return None
    try:
        current, prior = (datetime.strptime(s, "%B %d, %Y").date() for s in labels)
        ending = issuer_releases.specified_ending(question)
    except ValueError:
        return None
    if (
        not 350 <= (current - prior).days <= 380
        or (available and not 0 <= (day(available) - current).days <= 105)
        or (ending and not current.isoformat().startswith(ending))
    ):
        return None
    # A fiscal quarter number comes from the issuer's release heading. A
    # September closing date alone cannot identify a particular fiscal quarter.
    requested = re.search(
        r"\b(?:Q([1-4])|(first|second|third|fourth)[ -](?:fiscal[ -])?quarter)\b",
        question,
        re.IGNORECASE,
    )
    if requested:
        index = (
            int(requested[1])
            if requested[1]
            else issuer_releases.ORDINALS.index(requested[2].lower()) + 1
        )
        periods = {
            issuer_releases.quarter(p)
            for p in prose[:6]
            if re.search(r"\b(?:earnings|results)\b", p, re.IGNORECASE)
            and issuer_releases.QUARTER.search(p)
        }
        expected = issuer_releases.quarter(question) if not ending else None
        if len(periods) != 1:
            return None
        period = periods.pop()
        if (
            period[1] != index
            or (expected and expected != period)
            or period[0] not in {current.year, current.year + 1}
        ):
            return None

    def group(pattern, percentage=False):
        starts = [
            i for i, s in enumerate(rows) if re.fullmatch(pattern, s, re.IGNORECASE)
        ]
        if len(starts) != 1:
            return []
        literal = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
        value = rf"(?:\({literal}\)|[−-]?{literal})"
        cell = value + r" ?%" if percentage else r"(?:\$ ?)?" + value
        result = []
        for line in rows[starts[0] + 1 :]:
            if line.endswith(":") or re.match(
                r"(?:total|consolidated)\b", line, re.IGNORECASE
            ):
                break
            match = re.fullmatch(rf"([A-Za-z][\w &’'./-]{{0,55}}?) {cell} {cell}", line)
            if not match:
                return []
            result.append(match[1])
        return result

    names = group(r"(?:net )?(?:sales|revenues?):")
    if (
        len(names) < 2
        or len(set(names)) != len(names)
        or not any(
            group(f"{basis} (?:profit|income):") == names
            and group(f"{basis} margins?:", True) == names
            for basis in ("gross", "operating")
        )
    ):
        return None
    # A shortened row label is admissible only if the adjoining issuer note
    # explicitly pairs it with an expansion used in the question.
    note = re.match(
        r"[^.]{0,90}\breportable segments: [^.]{1,220}\."
        r"(?: In the table above, [^.]{1,300}\.)?",
        following,
        re.IGNORECASE,
    )

    def mentioned(name):
        acronym = re.fullmatch(r"[A-Z]{2,6}", name)
        if re.search(
            rf"(?<!\w){re.escape(name)}(?!\w)",
            question,
            0 if acronym else re.IGNORECASE,
        ):
            return True
        if note and acronym:
            words = " ".join(letter + r"[a-z-]*" for letter in name)
            alias = re.search(
                rf"\b({words}) \([“\"]{name}[”\"]\)", note[0], re.IGNORECASE
            )
            if alias and re.search(
                rf"\b{re.escape(alias[1])}\b", question, re.IGNORECASE
            ):
                return True
        return False

    if sum(map(mentioned, names)) < 2:
        return None
    text = " | ".join([caption[1], *rows] + ([note[0]] if note else []))
    return text if len(text) <= 1500 else None


def segment_sections(body, question, *, version=15, available=None, prose=None):
    """Retain printed row and column headings for large comparative tables.

    Keep rows intact. Do not carry a segment label into the next block or
    copy a monetary scale from an earlier table. No values are inferred.
    """
    parsed = Contents(body)
    query = tokens(question)
    symbols = set(re.findall(r"\b[A-Z]{2,10}\b", question)) - {
        "USD",
        "FY",
        "EPS",
        "EBIT",
        "EBITDA",
        "GAAP",
    }
    for label in re.findall(r"\b[A-Z][A-Za-z]*(?: [A-Z][A-Za-z]*){1,4}", question):
        words = label.split()
        for i, word in enumerate(words[:-1]):
            if word in symbols:
                symbols.add(word + "".join(w[0] for w in words[i + 1 :]))

    def named(line):
        # Include a row for an exact business name or an acronym, never a
        # partial name such as the shared "Division" in two regional names.
        entity = re.sub(r"(?i) (?:division|business|segment)$", "", line.rstrip(":"))
        if re.fullmatch(
            r"(?i)(?:net sales|operating income|total|results of operations|revenue|sales|expenses|costs and expenses|gross profit|gross margin)",
            entity,
        ):
            return False
        return entity in symbols or (
            len(entity) > 2
            and bool(
                re.search(rf"(?<!\w){re.escape(entity)}(?!\w)", question, re.IGNORECASE)
            )
        )

    choices = {}
    contexts = [*parsed.contexts, clean(parsed.context)]
    for i, raw_rows in enumerate(parsed.tables):
        context = contexts[i]
        rows = [clean(r.replace("\u200b", " ")) for r in raw_rows if r.strip()]
        if (
            len(rows) < 5
            or len(rows) > 180
            or not PERIOD_ROW.search(" ".join(rows[:4]))
        ):
            continue
        if version >= 15 and "segment" in context.lower():
            schedule = _segment_schedule(
                context,
                rows,
                contexts[i + 1],
                question,
                prose if prose is not None else ExhibitProse(body).paragraphs,
                available,
            )
            if schedule:
                choices[schedule] = 40
                continue
        # Keep the actual local unit label only when it ends the table caption.
        scale = re.search(
            r"\((?:dollars )?in (?:thousands|millions|billions)(?:, except [^()]{1,60})?\)(?: \(unaudited\))?:?$",
            context,
            re.IGNORECASE,
        )
        units = [scale[0]] if scale else []
        header = next(
            (i + 1 for i, r in enumerate(rows[:4]) if PERIOD_ROW.search(r)), None
        )
        if not header or sum(map(len, rows[:header])) > 380:
            continue
        head = rows[:header]
        rest = rows[header:]
        if (
            len(set(head)) != len(head)
            or sum(PERIOD_ROW.search(r) is not None for r in rest) > 3
        ):
            continue

        def offer(content, rank, prefix=(*units, *head)):
            text = " | ".join([*prefix, *content])
            if 70 <= len(text) <= 1500:
                choices[text] = max(choices.get(text, 0), rank)

        # Explicit segment header followed by rows of values on the same basis.
        for i, row in enumerate(rest):
            if not (2 <= len(row) <= 85 and named(row)) or re.search(r"[$%()\d]", row):
                continue
            block = []
            for item in rest[i + 1 : i + 13]:
                if not re.search(r"\d", item) or PERIOD_ROW.search(item):
                    break
                if BUSINESS_ROW.search(item):
                    block.append(item)
            if len(block) >= 2:
                offer(
                    [row, *block[:5]],
                    12
                    + len(query & tokens(" ".join(block)))
                    + 2 * int(len(block) <= 4),
                )
        # Named rows in comparative results summaries, including profit bridges.
        for row in rest:
            if (
                re.search(r"\d", row)
                and BUSINESS_ROW.search(row)
                and not PERIOD_ROW.search(row)
            ):
                metric = row.split("$")[0].split(" %")[0]
                if not re.search(
                    r"\b(?:EBIT(?:DA)?|margin|segment|comparable|transaction|organic|operating (?:profit|income)|net credit loss\w*)\b",
                    metric,
                    re.IGNORECASE,
                ):
                    continue
                # Exclude unlabeled rows belonging to one of several vertical groups.
                if row.split()[0] not in symbols or not query & tokens(metric):
                    continue
                group = [
                    other
                    for other in rest
                    if other.split()[:1] == row.split()[:1]
                    and BUSINESS_ROW.search(other)
                    and re.search(r"\d", other)
                    and not PERIOD_ROW.search(other)
                ]
                if row not in group[:4]:
                    continue
                offer(
                    group[:4],
                    5 + len(query & tokens(metric)) + int("margin" in metric.lower()),
                )
        # Repeated column labels delineate comparative blocks. Quote both period
        # rows alongside the corresponding sales lines, never a synthetic delta.
        if (
            len(head) == 2
            and head[0] in rest
            and symbols & set(head[0].split())
            and re.search(r"\b(?:total|consolidated)\b", head[0], re.IGNORECASE)
        ):
            starts = [i for i, r in enumerate(rows) if r == head[0]]
            if len(starts) == 2 and all(
                i + 2 < len(rows)
                and PERIOD_ROW.search(rows[i + 1])
                and re.match(
                    r"(?:Net )?(?:sales|revenues?)\b", rows[i + 2], re.IGNORECASE
                )
                for i in starts
            ):
                j = starts[1]
                offer([rows[2], *rows[j : j + 3]], 10)
    return sorted(choices, key=lambda s: (-choices[s], len(s), s))[:3]


def segment_narrative(prose, question):
    """Retain the named business and its adjoining regional bullets together."""
    if not re.search(
        r"\b(?:sales|margins?|revenue|volume|pricing|inventory|inventories|profit)\b",
        question,
        re.IGNORECASE,
    ):
        return []
    options = []
    for i, line in enumerate(prose):
        subject = re.match(
            r"^([A-Z][\w&-]*(?: [A-Z][\w&-]*){0,4})(?:[’']s?| (?:segment|division))\s+(?:total |net |operating )?(?:sales|revenue|income|margin|profit)\b",
            line,
            re.IGNORECASE,
        )
        if (
            not subject
            or not re.search(
                r"(?<!\w)" + re.escape(subject[1]) + r"(?!\w)", question, re.IGNORECASE
            )
            or not re.search(r"\b(?:quarter|Q[1-4]|20\d\d)\b", line, re.IGNORECASE)
        ):
            continue
        if not re.search(r"[$€£]\s*\d|\d\s*%", line) or not 65 <= len(line) <= 1000:
            continue
        block = line
        for detail in prose[i + 1 : i + 7]:
            # A new subject or heading terminates the group.
            if not detail.startswith(("•", "●")) or len(block) + len(detail) + 1 > 1320:
                break
            block += " " + detail
        options.append(block)
    return sorted(
        dict.fromkeys(options), key=lambda s: -len(tokens(question) & tokens(s))
    )[:2]


def excerpts(raw, parent, row, cutoff, name, question, *, version=18):
    base, available = identity(row, cutoff)
    links, numbered = _release_index(parent, row, question, version)
    if name not in links:
        raise ValueError("Unlinked release")
    body = raw.decode("utf-8", "replace")
    header = re.match(
        r"\s*<DOCUMENT>\s*<TYPE>(EX-99(?:\.\d{1,2})?)\s*<SEQUENCE>\d+\s*<FILENAME>(\S+)\s+",
        body,
    )
    if (
        not header
        or header[2] != name
        or body.count("<DOCUMENT>") != 1
        or not re.search(r"(?i)</body>\s*</html>\s*</TEXT>\s*</DOCUMENT>\s*$", body)
    ):
        raise ValueError("Missing or mismatched release header")
    if name in numbered and header[1] != numbered[name]:
        raise ValueError("Exhibit number differs from the linked release")
    names = re.findall(
        rb'(?i)name=["\x27]dei:EntityRegistrantName["\x27][^>]*>([^<]+)', parent
    )
    if version >= 10 and not any(part.strip() for part in names):
        names = registrant(parent)
    prose = ExhibitProse(body).paragraphs
    blocks = blocks_of(prose)
    core = {
        w.lower()
        for n in names
        for w in re.findall("[a-zA-Z]{3,}", n.decode("utf-8", "replace"))
    }
    core -= {
        "corp",
        "corporation",
        "common",
        "inc",
        "incorporated",
        "group",
        "class",
        "com",
        "ltd",
        "limited",
        "holdings",
        "the",
        "plc",
        "and",
        "financial",
        "company",
        "services",
        "enterprises",
    }
    if version >= 4 and STOCK.search(question):
        cover = Contents(parent.decode("utf-8", "replace"))
        if cover.matches(name, PRESENTATION, version) and not cover.matches(
            name, CUE, version
        ):
            # Accessible slide text often has only one table cell per page.
            # Its graph labels can be in drawing order. Expose only rows that
            # carry the inventory comparison and its units together.
            issuer = core.intersection(re.findall(r"[a-z]+", question.lower()))
            url = base + name
            return [
                Passage(
                    "SEC " + row[2] + " · " + header[1] + " inventory table",
                    url,
                    url,
                    "SEC EDGAR",
                    available,
                    KIND,
                    header[1] + " inventory table · " + row[1],
                    text,
                )
                for text in list(dict.fromkeys(inventory_tables(body, issuer)))[:2]
            ]
    if not core.intersection(re.findall(r"[a-z]+", question.lower())).intersection(
        re.findall(r"[a-z]+", " ".join(blocks).lower())
    ):
        return []
    if version >= 16 and volume_question(question):
        labels = Contents(parent.decode("utf-8", "replace")).tags.get(name, [])
        reports = [m[1] for t in labels if (m := _QUARTERLY_REPORT.fullmatch(clean(t)))]
        if reports:
            if reports != [header[1].removeprefix("EX-")]:
                return []
            url = base + name
            return [
                Passage(
                    "SEC " + row[2] + " · " + header[1] + " " + section,
                    url,
                    url,
                    "SEC EDGAR",
                    available,
                    KIND,
                    header[1] + " " + section + " · " + row[1],
                    text,
                )
                for text, section in volume_sections(
                    body, question, prose, available, core
                )
            ]
    deal = DEAL.search(question)
    query = (
        "all-stock exchange consideration premium regulatory approvals transaction close network synergies savings integration shareholders"
        if deal
        else "comparable sales gross operating margin revenue outlook guidance expects quarter earnings costs"
    )
    # Many issuers use one-row tables as bullet lists. Keep these as separate blocks
    # so a quote cannot cross into an unrelated paragraph or a neighbouring table.
    bullets = [
        r[0]
        for r in Contents(body).tables
        if len(r) == 1 and r[0].startswith(("•", "●"))
    ]
    points = (
        (
            r"per share|each share|shares for|exchange ratio",
            r"network synergies|transaction volume|merchant acceptance",
            r"expense synergies|cost savings",
            r"expected to close|subject to.{0,50}approval",
        )
        if deal
        else (
            r"comparable sales.{0,38}(?:declined|increased|decreased|fell)",
            r"(?:quarter|Q[1-4]).{0,100}(?:operating (?:income )?margin|gross margin)",
            r"expects.{0,60}(?:sales|revenue)|revenue is expected",
            r"(?:sales|revenue).{0,45}(?:grew|increased|up [0-9])",
            r"operating income (?:increased|was|decreased)",
        )
    )
    asked = tokens(question)
    selected = []
    for pattern in points:
        hits = [
            s
            for s in [*blocks, *bullets]
            if re.search(pattern, s, re.IGNORECASE)
            and re.search(r"\d", s)
            and len(s) <= 1150
        ]
        if hits:
            best = max(hits, key=lambda s: (len(asked & tokens(s)), -len(s)))
            selected.append(best)
            # A segment can dominate ranking and displace the consolidated
            # number it must be compared against. Keep the opening comparator.
            if not deal and hits[0] != best and re.search(r"sales|revenue", pattern):
                selected.append(hits[0])
    filtered = [
        s
        for s in blocks
        if not re.search(
            r"forward.looking statement|financial advisor|contact:|conference call|investor relations|non.gaap financial measures|all other rates",
            s,
            re.IGNORECASE,
        )
    ]
    # Do not make adjacent quotes out of disjoint source paragraphs.
    ranking = passages(filtered, query, question, limit=10)
    selected.extend(
        s for block in ranking for s in filtered if s in block and len(s) <= 1150
    )
    material = [(s, "release") for s in list(dict.fromkeys(selected))[:9]]
    if version >= 18 and OPERATING_VOLUME.search(question):
        for text in list(
            dict.fromkeys(operating_volumes(Contents(body), prose, question))
        )[:5]:
            material.append((text, "operating volumes"))
    if version >= 12:
        for item in revenue_signals(prose, question):
            if (item, "release") not in material:
                material.append((item, "quarterly outlook"))
        for item, label in additional_context(prose, question):
            if (item, "release") not in material:
                material.append((item, label))
    if version >= 13 and operating_results(question, version=version):
        material.extend(
            (text, "segment table")
            for text in segment_sections(
                body, question, version=version, available=available, prose=prose
            )
        )
    if version >= 14 and operating_results(question, version=version):
        material.extend(
            (p, "segment discussion")
            for p in segment_narrative(prose, question)
            if (p, "release") not in material
        )
    if (
        version >= 3
        and not deal
        and re.search(r"\bprofit|operating income", question, re.IGNORECASE)
    ):
        # Preserve the unadjusted and adjusted measures together. Segment
        # commentary is insufficient to reconstruct the consolidated change.
        profit = [
            b
            for b in bullets
            if len(b) <= 1150
            and re.search(
                r"^[•●] (?:reported )?operating (?:profit|income) (?:of |was )",
                b,
                re.IGNORECASE,
            )
            and re.search(r"\badjusted operating (?:profit|income)\b", b, re.IGNORECASE)
            and re.search(r"\d", b)
        ]
        for text in sorted(set(profit), key=lambda b: (len(b), b))[:2]:
            if (text, "release") not in material:
                material.append((text, "release"))
    if version >= 10 and LIQUIDITY.search(question):
        cash = [
            s
            for s in [*blocks, *bullets]
            if len(s) <= 740
            and CASH_FLOW.search(s)
            and re.search(
                r"[$€£]\s*\(?[\d,.]+\)?\s+(?:million|billion|thousand)\b",
                s,
                re.IGNORECASE,
            )
            and not re.search(
                r"\b(?:expects?|target|projects?|forecast|guidance|estimated|future)\b",
                s,
                re.IGNORECASE,
            )
        ]
        material.extend(
            (s, "release")
            for s in list(dict.fromkeys(cash))[:2]
            if (s, "release") not in material
        )
    if version >= 8 and PAYOUT.search(question):
        for cue in ("dividend", r"repurchas|buyback"):
            decisions = [
                z
                for z in [*blocks, *bullets]
                if len(z) <= 700
                and re.search(cue, z, re.IGNORECASE)
                and re.search(r"\$\s*\d", z)
                and re.search(
                    r"\b(?:declar\w+|approv\w+|authoriz\w+|pays?|paid|target\w*|repurchased|payable|increas\w+|plan\w*)\b",
                    z,
                    re.IGNORECASE,
                )
            ]
            if decisions:
                z = max(
                    decisions,
                    key=lambda z: (bool(re.search("board", z, re.IGNORECASE)), -len(z)),
                )
                if (z, "release") not in material:
                    material.append((z, "release"))
    if version >= 7 and NII.search(question):
        material.extend(bank_sections(body))
    if version >= 11 and (
        COMPARABLE.search(question)
        or re.search(
            r"\b(?:average ticket|customer transactions?)\b", question, re.IGNORECASE
        )
    ):
        material.extend(
            (s, "retail table")
            for s in list(dict.fromkeys(retail_detail(body, prose, available)))[:2]
        )
    if version >= 6 and COMPARABLE.search(question):
        material.extend(comparable_sections(body, prose))
    if (
        version >= 6
        and deal
        and (EARNINGS.search(question) or COMPARABLE.search(question))
    ):
        # A deal question can also ask for post-acquisition operating results.
        bridge = [
            s
            for s in [*blocks, *bullets]
            if len(s) <= 1150
            and re.search(
                r"\b(?:total|net|consolidated) (?:sales|revenues?)\b", s, re.IGNORECASE
            )
            and re.search(r"\d", s)
            and (
                COMPARABLE.search(s)
                or re.search(
                    r"\b(?:acquired|acquisition|inorganic)\b", s, re.IGNORECASE
                )
            )
        ]
        material.extend(
            (s, "release")
            for s in list(dict.fromkeys(bridge))[:2]
            if (s, "release") not in material
        )
    material.extend(
        (table, "table") for table in tables(body, question, version=version)
    )
    if version >= 17 and GUIDANCE_QUERY.search(question):
        updates = list(dict.fromkeys(updated_guidance(body)))
        if len(updates) == 1:
            material.append((updates[0], "guidance table"))
    if version >= 9:
        material.extend(
            (table, "guidance table")
            for table in revenue_outlook(body, question)
            if (table, "table") not in material
        )
    material.extend(
        (table, "statement")
        for table in statement_sections(body, question, inline=version >= 2)
    )
    url = base + name
    return [
        Passage(
            "SEC " + row[2] + " · " + header[1] + " " + section,
            anchored({"url": url, "proof": {}}, text)["url"]
            if section == "release"
            else url,
            url,
            "SEC EDGAR",
            available,
            KIND,
            header[1] + " " + section + " · " + row[1],
            text,
        )
        for block, section in material
        if (text := clean(block))
    ]


def original(directory, sha):
    if (
        directory is None
        or not isinstance(sha, str)
        or not re.fullmatch("[0-9a-f]{64}", sha)
    ):
        raise CaseError("Missing announcement proof")
    return directory / ("announcement-" + sha + ".htm")


def retain(directory, body):
    sha = digest(body)
    path = original(directory, sha)
    if not path.exists():
        publish(path, body)
    if read_saved_file(path) != body:
        raise CaseError("Announcement original changed")
    return sha


def search(cik, question, cutoff, http, html, directory):
    raw = http(ownership.SUBMISSIONS + f"CIK{int(cik):010d}.json", max_bytes=12_000_000)
    version = 16 if volume_question(question) else 15
    if GUIDANCE_QUERY.search(question):
        version = 17
    if OPERATING_VOLUME.search(question):
        version = 18
    status = {
        "source": SOURCE,
        "statement_version": version,
        "index_sha256": digest(raw),
        "originals": [],
        "failures": {},
    }
    result = []
    for row in _dated_rows(raw, cik, cutoff, question, http, status):
        base, _ = identity(row, cutoff)
        try:
            parent = html(base + row[5], max_bytes=4_000_000)
            links, numbered = _release_index(parent, row, question, 18)
            if numbered:
                status["statement_version"] = 18
        except (OSError, HTTPException, ValueError) as exc:
            if isinstance(exc, CaseError):
                raise
            status["failures"][row[1]] = getattr(exc, "code", type(exc).__name__)
            continue
        for name in links:
            try:
                child = html(base + name, max_bytes=4_000_000)
                found = excerpts(child, parent, row, cutoff, name, question)
            except (OSError, HTTPException, ValueError) as exc:
                if isinstance(exc, CaseError):
                    raise
                status["failures"][row[1] + "/" + name] = getattr(
                    exc, "code", type(exc).__name__
                )
                continue
            if found:
                status["originals"].append(
                    [row, retain(directory, parent), name, retain(directory, child)]
                )
                result.extend(found)
        if result:
            break
    return result, status


def verify(items, health, cutoff, directory, question):
    actual = [p for p in items if p.kind == KIND]
    expected = []
    for entry in health:
        if entry.get("source") != SOURCE:
            continue
        version = entry.get("statement_version", 1)
        if type(version) is not int or version not in (
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
        ):
            raise CaseError("Unrecognised announcement statement version")
        for row, sha, name, child_sha in entry["originals"]:
            parent = read_saved_file(original(directory, sha))
            child = read_saved_file(original(directory, child_sha))
            if digest(parent) != sha or digest(child) != child_sha or not question:
                raise CaseError("Changed announcement proof")
            try:
                found = excerpts(
                    child, parent, row, cutoff, name, question, version=version
                )
            except (ValueError, TypeError) as exc:
                raise CaseError("Invalid announcement parent, date or exhibit") from exc
            if not found:
                raise CaseError("Missing announcement text")
            expected.extend(found)
    if set(actual) != set(expected):
        raise CaseError("Announcement passage differs from its filing")


def hints(titles, question):
    """Reduce a document title to its literal issuer prefix. No fuzzy issuer matches."""
    names = []
    for t in titles:
        prefix = re.split(
            r"\s+(?:[-–—]\s+)?(?:Q[1-4]\b|FY\s*\d|20\d{2}\b|Form\s+\d|Earnings\b|Annual Report\b|Press Release\b|"
            r"(?:reports?|announces?|posts?)\s+(?:its\s+)?(?:fiscal|Q[1-4]|first|second|third|fourth|quarterly|20\d\d)\b|"
            r"(?:fiscal\s+)?(?:first|second|third|fourth)[ -]quarter\b|quarterly results\b)",
            t,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0]
        if prefix != t and len(prefix) > 2:
            names.append(prefix)
    names.extend(name for name in ownership.named_issuers(question) if len(name) > 2)
    for m in re.finditer(
        r"\b[A-Z][\w.&-]*(?:\s+[A-Z][\w.&-]*){0,3}\s+(?:Inc|Corp|Corporation|Ltd|plc)\b",
        question,
    ):
        names.append(m[0])
    return tuple(dict.fromkeys([*titles, *names]))


def dollar_table_basis(p, literal, quotes):
    """Only a dollar-tagged cell in a quoted operating row can inherit its scale."""
    if p.get("kind") != KIND or not re.search(r"\btable · ", p.get("locator", "")):
        return None
    rows = p["text"].split(" | ")
    if len(rows) < 3 or not re.fullmatch(r"\$\s*\(?\d[\d,]*(?:\.\d+)?\)?", literal):
        return None
    heading = re.match(
        r"\((?:Thousands|Millions|Billions) of dollars\)", rows[1], re.IGNORECASE
    )
    if (
        not heading
        or len(re.findall(r"\b20\d\d\b", rows[1])) < 2
        or not any(rows[1] in q for q in quotes)
    ):
        return None
    if not re.search(
        r"\b(?:sales|revenues?|profit|income|expenses?|costs?|loss|EBIT(?:DA)?)\b",
        rows[0],
        re.IGNORECASE,
    ) or not re.search(r"\bsegment\b", rows[0], re.IGNORECASE):
        return None
    if (
        len(re.findall(r"\b(?:million|billion|thousand)s?\b", p["text"], re.IGNORECASE))
        != 1
    ):
        return None
    values = [
        r
        for r in rows[2:]
        if any(r in q for q in quotes)
        and re.search(r"(?<!\S)" + re.escape(literal) + r"(?![0-9.,)]|\s*%)", r)
    ]
    if len(values) != 1 or re.search(
        r"\b(?:margin|rate|per.share|per.unit|EPS)\b", values[0], re.IGNORECASE
    ):
        return None
    return heading[0]


def contribution_points(p, literal, quotes, prefix):
    """Bind a signed contribution to its named column, period and total growth.

    A percent sign elsewhere in the row cannot grant a unit to an arbitrary cell.
    Accept only the single company total with an exact additive reconciliation.
    """
    if p.get("kind") != KIND or " table " not in p.get("locator", ""):
        return False
    rows = p["text"].split(" | ")
    if len(rows) < 4 or not re.fullmatch(
        r"\d+ Weeks Ended \d{1,2}/\d{1,2}/\d{4}", rows[0]
    ):
        return False
    header = (
        "Organic % Change, Non-GAAP Measure(a) Organicvolume(b) Effective net pricing"
    )
    if (
        not rows[2].startswith("Net Revenue Year over Year % Change ")
        or not rows[2].endswith(header)
        or sum(s.startswith("Total ") for s in rows) != 1
        or not all(
            any(token in quote for quote in quotes)
            for token in (
                rows[0],
                "Net Revenue Year over Year % Change",
                header,
                rows[-1],
            )
        )
    ):
        return False
    cell = r"(\d{1,2}(?:\.\d)?|\(\d{1,2}(?:\.\d)?\))"
    adj = r"(?:\d{1,2}(?:\.\d)?|\(\d{1,2}(?:\.\d)?\)|—)"
    total = re.fullmatch(rf"Total {adj} % {adj} {adj} {cell} % {cell} {cell}", rows[-1])
    if not total:
        return False
    from decimal import Decimal

    def number(x):
        return -Decimal(x[1:-1]) if x.startswith("(") else Decimal(x)

    if number(total[1]) != number(total[2]) + number(total[3]):
        return False
    role = re.search(
        r"\b(organic volume|effective net pricing) (?:contributed|added|accounted for)(?: about| approximately)? $",
        prefix,
        re.IGNORECASE,
    )
    return bool(
        role and literal == total[2 if role[1].lower() == "organic volume" else 3]
    )


def driver_basis(p, literal, quotes):
    """A two-factor rate bridge must reconcile across *all* printed columns, within rounding."""
    from decimal import Decimal as D

    if p.get("kind") != KIND or " table " not in p.get("locator", ""):
        return None
    pieces = p["text"].split(" | ")
    if len(pieces) < 5:
        return None
    *head, total, drivers, left, right = pieces
    marker = re.fullmatch(r"Drivers of change in ([\w -]+):", drivers, re.IGNORECASE)
    if not marker or not any(total in q for q in quotes):
        return None
    metric = marker[1].lower()
    if not total.lower().startswith(metric + " change ") or len(total) > 190:
        return None
    if not re.match(
        r"^(?:number of )?(?:transactions|purchases|units sold|orders) [\d(]",
        left,
        re.IGNORECASE,
    ):
        return None
    if not re.match(
        r"^average (?:transaction amount|order value|selling price|ticket|purchase amount) [\d(]",
        right,
        re.IGNORECASE,
    ):
        return None
    number = r"(?:\(\d{1,2}\.\d\)|\d{1,2}\.\d)"

    def series(row, rate):
        values = re.search(
            r"(?<!\w)("
            + number
            + (r" %" if rate else "")
            + r"(?: "
            + number
            + (r" %" if rate else "")
            + r"){1,7})$",
            row,
        )
        if not values or re.search(r"[\d$%()]", row[: values.start()]):
            return []
        return re.findall(number, values[1])

    counts, amounts, net = (
        series(left, False),
        series(right, False),
        series(total, True),
    )
    if not (len(counts) == len(amounts) == len(net) >= 2):
        return None
    if len(re.findall(r"\b(?:19|20)\d\d\b", " ".join(head))) != len(net):
        return None
    if not any(
        literal in cells and any(row in q for q in quotes)
        for row, cells in [(left, counts), (right, amounts)]
    ):
        return None

    def signed(s):
        return -D(s[1:-1]) if s.startswith("(") else D(s)

    for n, a, y in zip(counts, amounts, net, strict=True):
        x, z = signed(n), signed(a)
        # Each printed cell rounds to one decimal place. Test overlap of
        # the product interval with the reported total's rounding interval.
        half = D(".05")
        low = (100 + x - half) * (100 + z - half) / 100 - 100
        high = (100 + x + half) * (100 + z + half) / 100 - 100
        if not low - half <= signed(y) <= high + half:
            return None
    return total


_OPERATIONS = re.compile(
    r"\b(?:condensed )?(?:consolidated )?statements? of (?:operations|income|earnings)(?: \(unaudited\))?$",
    re.IGNORECASE,
)
_INLINE_SCALE = re.compile(
    r"\(in (millions|thousands|billions)(?:, except per[ -]share (?:amounts|data))?\)",
    re.IGNORECASE,
)
_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_MONEY = re.compile(rf"(?:{_NUMBER}|\({_NUMBER}\))")


def _inline_columns(rows):
    """An income statement with repeated current, prior, dollar and percent columns."""
    if len(rows) < 3 or not (scale := _INLINE_SCALE.match(rows[2])):
        return None
    periods = re.findall(
        r"\b(?:months?|weeks?|quarters?) ended\b", rows[0], re.IGNORECASE
    )
    dates = re.findall(r"\b[a-zA-Z]{3,9} \d{1,2},", rows[1])
    columns = rows[2][scale.end() :].strip()
    group = r"((?:19|20)\d{2}) ((?:19|20)\d{2}) \$ Change % Change"
    if (
        not 1 <= len(periods) <= 2
        or len(dates) != len(periods)
        or " ".join(dates) != rows[1]
        or not re.fullmatch(" ".join([group] * len(periods)), columns, re.IGNORECASE)
    ):
        return None
    years = re.findall(group, columns, re.IGNORECASE)
    if any(int(a) <= int(b) for a, b in years):
        return None
    try:
        for label, pair in zip(dates, years, strict=True):
            for year in pair:
                datetime.strptime(label + " " + year, "%B %d, %Y")
    except ValueError:
        return None
    return scale, len(periods)


def _inline_basis(pieces, literal):
    """Dollar scales apply to reported levels, never to rate, change or share columns."""
    header = _inline_columns(pieces[1:4])
    if not header or not _OPERATIONS.fullmatch(pieces[0]):
        return None
    scale, groups = header
    amount = literal.removeprefix("$ ").replace(" )", ")")
    if not _MONEY.fullmatch(amount):
        return None
    found = False
    for row in pieces[4:]:
        row = row.replace(" )", ")")
        if amount not in row.split():
            continue
        if re.search(
            r"\b(?:shares?|per|units?|gallons?|millions?|thousands?|billions?)\b|[€£¥]",
            row,
            re.IGNORECASE,
        ):
            return None
        start = re.search(r"(?:^| )(?=\$ |\(?\d|[–—-] )", row)
        if not start:
            return None
        cells = row[start.start() :].replace("$ ", "").split()
        if len(cells) != groups * 4:
            return None
        for i, cell in enumerate(cells):
            if cell in {"–", "—", "-"}:
                continue
            if i % 4 == 3:
                if cell != "NM" and not (
                    cell.endswith("%") and _MONEY.fullmatch(cell[:-1])
                ):
                    return None
            elif not _MONEY.fullmatch(cell):
                return None
            if cell == amount:
                if i % 4 >= 2:
                    return None
                found = True
    if found and any("$ " in row for row in pieces[4:]):
        return scale[0], scale[1]
    return None


def statement_sections(body, question, *, inline=True):
    """Keep the scale, exception, period order and intact statement section together."""
    parsed = Contents(body)
    wanted = tokens(question)
    scored = []
    for context, rows in zip(parsed.contexts, parsed.tables, strict=True):
        header = re.search(
            r"(?:consolidated\s+)?statements? of (?:operations|earnings|income|profit or loss)[^|]{0,90}?\(in (?:millions|thousands|billions)[^()]{0,136}\)$",
            context,
            re.IGNORECASE,
        )
        if not 12 <= len(rows) <= 150:
            continue
        if (
            not header
            and inline
            and (title := _OPERATIONS.search(context))
            and _inline_columns(rows)
        ):
            # Keep full consecutive rows, including the year-to-date group, scale
            # and both change columns. No splicing figures out of the long table.
            end = next(
                (
                    i + 1
                    for i, r in enumerate(rows[:32])
                    if re.match(r"operating (?:income|profit|loss)\b", r, re.IGNORECASE)
                ),
                None,
            )
            if end and end > 4:
                summary = clean(" | ".join([title[0], *rows[:end]]))
                if len(summary) <= 1550:
                    scored.append((len(wanted & tokens(summary)), summary))
            continue
        if not header:
            continue
        if not re.search(
            r"\b(?:months?|weeks?|quarter)s? ended\b", rows[0], re.IGNORECASE
        ):
            continue
        if len(re.findall(r"\b(?:19|20)\d{2}\b", rows[1])) < 2:
            continue
        # Keep the opening profitability bridge through operating income.
        end = next(
            (
                k + 1
                for k, row in enumerate(rows)
                if re.match(
                    r"(?:operating (?:income|profit|loss)|income from operations)\b",
                    row,
                    re.IGNORECASE,
                )
            ),
            None,
        )
        if end and end <= 22:
            summary = clean(" | ".join([header[0], *rows[:end]]))
            if len(summary) <= 1550:
                scored.append((len(wanted & tokens(summary)), summary))
        # Only a complete category breakdown through its own printed total.
        for index, row in enumerate(rows[2:], 2):
            if not re.search(
                r"(?:sales|revenue)s? by (?:category|product|region|segment|reportable segment|geograph\w*)",
                row,
                re.IGNORECASE,
            ):
                continue
            subtotal = next(
                (
                    n + 1
                    for n in range(index + 1, len(rows))
                    if re.match(
                        r"total (?:net )?(?:sales|revenues?)\b", rows[n], re.IGNORECASE
                    )
                ),
                None,
            )
            if not subtotal or subtotal - index > 18:
                continue
            section = clean(
                " | ".join([header[0], *rows[:2], "…", *rows[index:subtotal]])
            )
            if len(section) <= 1550:
                scored.append((len(wanted & tokens(section)), section))
    return [
        t
        for score, t in sorted(scored, key=lambda pair: (-pair[0], pair[1]))[:3]
        if score >= 2
    ]


def repeated_total(p, pieces, row, peers):
    """Disambiguate a parenthesized note only with the same complete, unmarked total."""
    note = re.fullmatch(
        r"(Total (?:net )?(?:sales|revenues?)) (\(\d{1,2}\)) (.+)", row, re.IGNORECASE
    )
    if not note or not p.get("edition"):
        return False
    exact = (note[1] + " " + note[3]).replace("$ ", "")
    for other in peers:
        if any(
            p.get(field) != other.get(field)
            for field in ("kind", "edition", "available", "locator")
        ):
            continue
        parts = other["text"].split(" | ")
        if parts[:3] != pieces[:3]:
            continue
        if any(t.startswith(note[2] + " ") for t in parts[3:]) and any(
            t.replace("$ ", "") == exact for t in parts[3:]
        ):
            return True
    return False


def statement_basis(p, literal, peers=()):
    """Resolve only a monetary cell from the bounded operating statement, excluding share rows."""
    if p.get("kind") != KIND or " statement " not in p.get("locator", ""):
        return None
    pieces = p["text"].split(" | ")
    if len(pieces) < 5:
        return None
    if _OPERATIONS.fullmatch(pieces[0]):
        return _inline_basis(pieces, literal)
    header = re.search(
        r"\(In (millions|billions|thousands)(?:, except (?:number of shares, which are reflected in (?:millions|thousands), and )?(?:per-share|per share) (?:amounts|data))?(?:; unaudited)?\)$",
        pieces[0],
        re.IGNORECASE,
    )
    columns = len(re.findall(r"\b(?:19|20)\d\d\b", pieces[2]))
    if (
        not header
        or columns < 2
        or not re.fullmatch(r"\(?\d[\d,]*(?:\.\d+)?\)?", literal)
    ):
        return None
    matched = False
    for i, piece in enumerate(pieces):
        if literal not in piece.split():
            continue
        cells = re.findall(r"(?:^| )(\(?\d[\d,]*(?:\.\d+)?\)?)(?= |$)", piece)
        if len(cells) == columns + 1 and repeated_total(p, pieces, piece, peers):
            cells = cells[1:]
        if (
            i < 3
            or re.search(
                r"shares? (?:used|outstanding)|per.share|earnings per|%|million|thousand|billion|units sold|[£€¥]",
                piece,
                re.IGNORECASE,
            )
            or len(cells) != columns
            or literal not in cells
        ):
            return None
        matched = True
    if not matched or not re.search(r"\$ \d", " ".join(pieces[3:])):
        return None
    return header[0], header[1]
