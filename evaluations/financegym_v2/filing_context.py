"""Read more of a dated filing by joining overlapping excerpts on the verified source page."""

import math
import re
from collections import Counter, defaultdict
from dataclasses import replace
from functools import lru_cache
from urllib.parse import urlsplit

from scripts.sol_baseline import json_bytes

from . import publisher_search
from .evidence import day, tokens
from .filing_pages import HEADINGS, INTENTS, LINE_ITEMS, NUMERIC, QUERY_ROWS


def wire_chars(items):
    """Match the formatted UTF-8 prompt, including each passage's citation metadata."""
    packet = {f"P{i}": p.public() for i, p in enumerate(items, 1)}
    return len(json_bytes({"passages": packet}))


@lru_cache(maxsize=8192)
def fingerprints(text):
    words = re.findall(r"[^\W_]+", text.casefold())
    return frozenset(zip(words, words[1:], words[2:]))


def pack_page(passages, views):
    """Every joined passage must be a single continuous excerpt of one original page rendering."""
    tracked = []
    for p in sorted(passages, key=lambda row: (-len(row.text), row.text)):
        if any(p.text in text for text in tracked):
            continue
        text = p.text
        while True:
            best = None
            for view in views:
                start = view.find(text)
                if start < 0:
                    continue
                end = start + len(text)
                for i, other in enumerate(tracked):
                    other_start = view.find(other)
                    if other_start < 0:
                        continue
                    other_end = other_start + len(other)
                    shared = min(end, other_end) - max(start, other_start)
                    if shared < -1:
                        continue
                    span = view[min(start, other_start) : max(end, other_end)]
                    if best is None or shared > best[0]:
                        best = (shared, i, span)
            if best is None:
                break
            _, i, text = best
            tracked.pop(i)
        tracked.append(text)
    return [replace(passages[0], text=t) for t in tracked]


def has_statement(view, families):
    for family in families:
        labels = sum(bool(pattern.search(view)) for pattern in LINE_ITEMS[family])
        if labels >= 4 and HEADINGS[family].search(view):
            return True
        # Broken word spacing in PDF headings is common; the reported rows still identify it.
        if labels >= 6 and "consolidated" in view.casefold():
            return True
    return False


def expand_filing_context(evidence, candidates, question, cutoff):
    """Run only on long, dated publisher editions already represented in the evidence."""
    end = day(cutoff)
    editions = {
        (p.edition, p.publisher, p.available, p.title)
        for p in evidence.values()
        if p.kind == "publisher_pdf" and day(p.available) <= end
    }
    if not editions:
        return evidence
    views = {}
    conflicts = set()
    for p in candidates:
        if not p.page_views or p.kind != "publisher_pdf":
            continue
        if (p.edition, p.publisher, p.available, p.title) not in editions:
            continue
        url = urlsplit(p.edition)
        if url.scheme != "https" or not url.hostname:
            continue
        page = re.fullmatch(r"p\. ([1-9]\d*)", p.locator)
        if page is None or p.url != p.edition + "#page=" + page[1]:
            continue
        key = (p.edition, p.locator)
        if key in views and views[key] != p.page_views:
            conflicts.add(key)
        else:
            views[key] = p.page_views
    for key in conflicts:
        del views[key]
    if len(views) < 18:
        return evidence
    visible = list(evidence.values())
    result = read_more(visible, candidates, question, cutoff, views)
    if visible == result:
        return evidence
    return {f"P{i}": p for i, p in enumerate(result, 1)}


def read_more(visible, candidates, question, cutoff, views):
    """Expand admitted long filings, bounded by both the original excerpts and serialized packet."""
    if not visible or not question.strip():
        return list(visible)
    end = day(cutoff)
    anchors = {
        (p.edition, p.publisher, p.available, p.title)
        for p in visible
        if p.kind == "publisher_pdf"
    }
    eligible = []
    pages = defaultdict(set)
    for p in candidates:
        if (
            p.kind != "publisher_pdf"
            or (p.edition, p.publisher, p.available, p.title) not in anchors
            or day(p.available) > end
        ):
            continue
        url = urlsplit(p.url)
        page = re.fullmatch(r"p\. ([1-9]\d*)", p.locator)
        key = (p.edition, p.locator)
        if (
            not page
            or url.scheme != "https"
            or not url.hostname
            or p.url != p.edition + "#page=" + page[1]
            or key not in views
            or not any(p.text in view for view in views[key])
        ):
            continue
        pages[p.edition].add(p.locator)
        eligible.append(p)
    long = {k for k, v in pages.items() if len(v) >= 18}
    if not long:
        return list(visible)
    groups = defaultdict(list)
    for p in visible:
        if (
            p.kind == "publisher_pdf"
            and p.edition in long
            and (p.edition, p.locator) in views
        ):
            groups[p.edition, p.locator].append(p)
    original = set(visible)
    # Give each cited page an anchor. Reserve the remaining space for longer statement or
    # narrative context on pages whose headings, line items and query terms support the request.
    wanted = tokens(question)
    row_terms = [pattern for trigger, pattern in QUERY_ROWS if trigger.search(question)]
    families = [
        family for family, trigger in INTENTS.items() if trigger.search(question)
    ]

    def excerpt_score(p):
        n = len(tokens(p.text) & wanted)
        labels = sum(bool(pattern.search(p.text)) for pattern in row_terms)
        return n + labels + min(3, len(NUMERIC.findall(p.text)) / 6) * bool(families)

    years = set(re.findall(r"(?<!\d)(?:19|20)\d{2}(?!\d)", question))
    forward = re.search(
        r"\b(?:expect\w*|forecast\w*|schedul\w*|project\w*|anticipat\w*|will|planned)\b",
        question,
        re.IGNORECASE,
    )
    merged = {}
    for key, part in groups.items():
        best = max(part, key=lambda p: (excerpt_score(p), len(p.text), p.text))
        # An original statement can split the header, reporting periods and input rows
        # between excerpts. A future payment schedule can put its date in a separate row.
        preserve_table = any(
            len(NUMERIC.findall(view)) >= 12 and has_statement(view, families)
            for view in views[key]
        )
        preserve_schedule = (
            forward
            and years
            and any(
                len(NUMERIC.findall(view)) >= 12
                and all(y in view for y in years)
                and re.search(
                    r"\b(?:estimated|expected|scheduled|projected|anticipated|future|payable|maturities)\b",
                    view,
                    re.IGNORECASE,
                )
                for view in views[key]
            )
        )
        # Distinct measurements from one release can share a page. Collapsing
        # these to the highest lexical match drops evidence deliberately
        # selected for revisions or a different series. Join only literal spans.
        release = publisher_search.macro_lead(key[0], cutoff) is not None
        keep = (
            part
            if preserve_table or preserve_schedule or release
            else [p for p in part if p == best or len(p.text) < 340]
        )
        merged[key] = pack_page(keep, views[key])
    anchors_order = {key: value[0] for key, value in groups.items()}

    def packet():
        output = []
        for p in visible:
            key = (p.edition, p.locator)
            if p.kind != "publisher_pdf" or key not in groups:
                output.append(p)
            elif p == anchors_order[key]:
                output.extend(merged[key])
        output.extend(p for key in merged if key not in groups for p in merged[key])
        return output

    base = packet()
    max_chars = sum(len(p.text) for p in visible)
    max_wire = wire_chars(visible)
    chars = sum(len(p.text) for p in base)
    if chars > max_chars or wire_chars(base) > max_wire:
        return list(visible)
    pool = [p for p in eligible if p.edition in long]
    bodies = [tokens(p.text) for p in pool]
    freq = Counter(t for body in bodies for t in wanted & body)
    idf = {t: math.log1p((len(pool) + 1) / (n + 1)) for t, n in freq.items()}
    covered = {
        key: set().union(*(fingerprints(t.text) for t in texts))
        for key, texts in merged.items()
    }
    page_scores = defaultdict(float)
    passages = []
    for p, body in zip(pool, bodies):
        common = wanted & body
        lexical = sum(idf[t] for t in sorted(common))
        financial = sum(bool(pattern.search(p.text)) for pattern in row_terms)
        heading = any(HEADINGS[family].search(p.text) for family in families)
        figure = len(NUMERIC.findall(p.text)) >= 5
        score = lexical + 2.4 * financial + 3.0 * (heading and figure)
        key = (p.edition, p.locator)
        page_scores[key] = max(page_scores[key], score)
        passages.append((key, p, score))
    # Treat full statement pages as an alternative to a short passage. Repeated chunks of
    # one table commonly omit the header, final totals or period labels needed to interpret it.
    representatives = {(p.edition, p.locator): p for p in eligible if p.edition in long}
    context_candidates = []
    for key, representative in representatives.items():
        if key not in groups and not families:
            continue
        for view in views[key]:
            if len(view) < 100 or len(view) > 25000:
                continue
            statement = max(
                (
                    sum(bool(r.search(view)) for r in LINE_ITEMS[fam])
                    for fam in families
                    if HEADINGS[fam].search(view)
                ),
                default=0,
            )
            if statement < 4 and key not in groups:
                continue
            page_prior = (1 + 0.35 * len(groups.get(key, []))) * (1 + statement / 2)
            score = (page_scores[key] + 2) * page_prior
            adjacent = [v for v in merged.get(key, []) if v.text in view]
            context_candidates.append(
                (-score, key[0], key[1], view, replace(representative, text=view))
            )
            for anchor in adjacent:
                pos = view.find(anchor.text)
                for width in (600, 1200):
                    start = max(0, pos - width)
                    end = min(len(view), pos + len(anchor.text) + width)
                    if start:
                        start = view.find(" ", start, pos) + 1 or pos
                    if end < len(view):
                        end = max(
                            pos + len(anchor.text),
                            view.rfind(" ", pos + len(anchor.text), end),
                        )
                    span = view[start:end]
                    if span != view and span != anchor.text:
                        context_candidates.append(
                            (
                                -0.75 * score,
                                key[0],
                                key[1],
                                span,
                                replace(representative, text=span),
                            )
                        )
    scored = list(context_candidates)
    for key, p, score in passages:
        grams = fingerprints(p.text)
        if not grams:
            continue
        novelty = len(grams - covered.get(key, set())) / len(grams)
        strength = (
            (1.08 if p in original else 1)
            * (0.55 * score + 0.45 * page_scores[key])
            * (1 + 0.30 * min(4, len(groups.get(key, []))))
        )
        if novelty and strength:
            scored.append((-strength * novelty, p.edition, p.locator, p.text, p))
    for _, edition, locator, _, p in sorted(scored, key=lambda x: x[:4]):
        if max_chars - chars < 60:
            break
        key = (edition, locator)
        grams = fingerprints(p.text)
        known = covered.get(key, set())
        if len(grams - known) < 0.15 * len(grams):
            continue
        previous = merged.get(key, [])
        trial = pack_page([*previous, p], views[key])
        cost = sum(len(v.text) for v in trial) - sum(len(v.text) for v in previous)
        if chars + cost > max_chars:
            continue
        merged[key] = trial
        size = wire_chars(packet())
        if size > max_wire:
            if previous:
                merged[key] = previous
            else:
                del merged[key]
            continue
        covered.setdefault(key, set()).update(grams)
        chars += cost
    return packet()
