"""Bind each model-directed public search to its request, dated passages and metered assignment."""

import json
import re
from dataclasses import replace
from pathlib import Path
from xml.etree.ElementTree import ParseError

from scripts.disney_hulu_case import CaseError, read_saved_file
from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes

from . import (
    duty_schedule,
    issuer_events,
    ownership,
    publisher_search,
    stats_nz,
    tenders,
    trade_fact_sheets,
)
from .evidence import Passage, clean, day, digest
from .gateway import PublicGateway


class PendingSearch(Exception):
    """A partially completed assignment has not recorded its next web request."""


def validate_passages(passages, cutoff):
    from .research_policy import admissible

    for passage in passages:
        if not admissible(passage, cutoff):
            raise CaseError("Ineligible passage in web search response")


def page_identity(p):
    page = re.fullmatch(r"p\. ([1-9]\d*)", p.locator)
    if p.kind != "publisher_pdf" or not page or p.url != p.edition + "#page=" + page[1]:
        raise CaseError("Private page text has an invalid PDF citation")
    return p.edition, p.locator, p.publisher, p.available, p.title


def page_witnesses(passages):
    """Persist the plain and layout renderings once per verified original PDF page."""
    entries = {}
    for index, passage in enumerate(passages):
        if not passage.page_views:
            continue
        key = page_identity(passage)
        entry = entries.setdefault(
            key, {"indices": [], "views": list(passage.page_views)}
        )
        if entry["views"] != list(passage.page_views):
            raise CaseError("Conflicting original renderings for one PDF page")
        entry["indices"].append(index)
    return list(entries.values())


def verify_ownership(passages, health, cutoff, directory, question):
    rows = [p for p in passages if p.kind == ownership.KIND]
    filings = [
        e for e in health if e.get("source") == "SEC Form 4" and e.get("originals")
    ]
    if not rows and not filings:
        return
    if directory is None or not question:
        raise CaseError("Missing original ownership source directory or question")
    start, end = ownership.window(question, cutoff)
    expected = []
    legacy = set()
    sources = {}
    for entry in filings:
        if entry["transaction_window"] != [str(start), str(end)]:
            raise CaseError("Wrong ownership transaction window")
        found = []
        cik = entry["cik"]
        for original in entry["originals"]:
            acc, sha, url = (
                original["accession"],
                original["sha256"],
                original["raw_url"],
            )
            base = ownership.ARCHIVES + cik + "/" + acc.replace("-", "") + "/"
            if (
                not re.fullmatch(r"[1-9]\d{0,9}", cik)
                or not ownership.ACCESSION.fullmatch(acc)
                or not re.fullmatch("[0-9a-f]{64}", sha)
                or not url.startswith(base)
                or "/" in url[len(base) :]
                or not ownership.PRIMARY.fullmatch(url[len(base) :])
                or not day(original["filed"])
                <= day(original["available"])
                <= day(cutoff)
            ):
                raise CaseError("Invalid SEC ownership receipt")
            proof = (sha, original["available"])
            if url in sources and sources[url] != proof:
                raise CaseError("Conflicting SEC ownership originals")
            raw = read_saved_file(directory / f"sec-ownership-{sha}.xml")
            if digest(raw) != sha:
                raise CaseError("SEC ownership original changed")
            if url in sources:
                raise CaseError("Duplicate ownership receipt")
            sources[url] = proof
            if "primary" not in original:
                legacy.add(url)
            transactions = ownership.replay_transactions(raw, original, cik, start, end)
            if not transactions:
                raise CaseError("No matching ownership transaction")
            found.extend(transactions)
        expected.extend(ownership.sample(found, question))
    actual = []
    for p in rows:
        url = re.sub(r"/xslF345X\d{2}/", "/", p.edition)
        if p.url != p.edition or url not in sources or sources[url][1] != p.available:
            raise CaseError("SEC ownership citation lacks its dated original")
        # Earlier receipts only saved the raw URL. Normalise the stylesheet
        # wrapper for those receipts, without trusting any extracted fields.
        actual.append(replace(p, url=url, edition=url) if url in legacy else p)
    if actual != expected:
        raise CaseError("Ownership passages differ from the original transactions")


def restore_passages(envelope, cutoff, directory=None, question=None):
    """Legacy receipts contain public excerpts only. Never infer a private page for them."""
    rows = envelope["passages"]
    if not isinstance(rows, list) or any(
        not isinstance(p, dict) or "page_views" in p for p in rows
    ):
        raise CaseError("Invalid public passage in web search receipt")
    passages = [Passage(**p) for p in rows]
    validate_passages(passages, cutoff)
    publisher_search.verify_approvals(
        passages, envelope.get("search_health", []), directory, question, cutoff
    )
    stats_nz.verify(
        passages, envelope.get("search_health", []), cutoff, directory, question
    )
    try:
        verify_ownership(
            passages, envelope.get("search_health", []), cutoff, directory, question
        )
    except CaseError:
        raise
    except (KeyError, ValueError, TypeError, AttributeError, ParseError) as exc:
        raise CaseError("Invalid ownership filing proof") from exc
    duty_schedule.verify(passages, envelope.get("search_health", []), cutoff, directory)
    issuer_events.verify(
        passages, envelope.get("search_health", []), cutoff, directory, question
    )
    tenders.verify(
        passages, envelope.get("search_health", []), cutoff, directory, question
    )
    trade_fact_sheets.verify_originals(
        passages, envelope.get("search_health", []), cutoff, directory
    )
    entries = envelope.get("pdf_page_witnesses", [])
    if not isinstance(entries, list):
        raise CaseError("Invalid private PDF page witnesses")
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"indices", "views"}:
            raise CaseError("Invalid private PDF page witness")
        indices, views = entry["indices"], entry["views"]
        if (
            not isinstance(views, list)
            or not 1 <= len(views) <= 2
            or not all(isinstance(v, str) and v and clean(v) == v for v in views)
            or len(set(views)) != len(views)
            or not isinstance(indices, list)
            or not indices
            or not all(type(i) is int and 0 <= i < len(passages) for i in indices)
            or indices != sorted(set(indices))
        ):
            raise CaseError(
                "Invalid rendering or reference index in private PDF witness"
            )
        key = page_identity(passages[indices[0]])
        if key in seen:
            raise CaseError("Duplicate private PDF page witness")
        seen.add(key)
        original = tuple(views)
        for i in indices:
            p = passages[i]
            if page_identity(p) != key or not any(
                p.text and p.text in v for v in original
            ):
                raise CaseError("PDF page does not contain the cited original excerpt")
            passages[i] = replace(p, page_views=original)
    return passages


class WebSession:
    def __init__(self, task, directory):
        self.task = task
        self.directory = Path(directory)
        self.policy = digest(
            json_bytes(
                {
                    "source": "dated-public-web/1",
                    "question": task.question,
                    "cutoff": task.cutoff,
                    "seeded_editions": 0,
                }
            )
        )
        self.gateway = None

    def bind(self, record, save=None):
        """Replay committed receipts when present. Only the funded meter supplies a save callback."""
        if (
            record["corpus_sha256"] != self.policy
            or record["ticket"]["cutoff"] != self.task.cutoff
            or record["ticket"]["question"] != self.task.question
        ):
            raise CaseError("Web search does not match assignment")

        def search(jobs, cutoff):
            if cutoff != self.task.cutoff:
                raise CaseError("Changed web search cutoff")
            if self.directory.is_symlink() or self.directory.parent.is_symlink():
                raise CaseError("Invalid web search directory")
            request = {
                "policy": self.policy,
                "max_date": cutoff,
                "jobs": [j.model_dump() for j in jobs],
            }
            key = digest(json_bytes(request))
            path = self.directory / (key + ".json")
            seen = record.get("web_receipts", {})
            if key in seen:
                raw = read_saved_file(path)
                if digest(raw) != seen[key]:
                    raise CaseError("Web search receipt changed")
                envelope = json.loads(raw)
            elif save is None:
                raise PendingSearch
            else:
                # Uncommitted files can only precede the next model call. Rebuild from the
                # gateway's original-edition cache before binding the receipt to the meter.
                self.directory.mkdir(parents=True, exist_ok=True)
                if self.gateway is None:
                    self.gateway = PublicGateway(
                        self.task, self.directory, self.directory
                    )
                    self.gateway.library = []
                start = len(self.gateway.health)
                result = self.gateway(jobs, cutoff)
                validate_passages(result, cutoff)
                envelope = {
                    "request": request,
                    "passages": [p.public() for p in result],
                    "search_health": self.gateway.health[start:],
                }
                private_pages = page_witnesses(result)
                if private_pages:
                    envelope["pdf_page_witnesses"] = private_pages
                # Validate before the caller commits the receipt hash to its charge record.
                restored = restore_passages(
                    envelope, cutoff, self.directory, self.task.question
                )
                raw = json_bytes(envelope)
                if path.is_symlink():
                    raise CaseError("Invalid web search receipt path")
                publish(path, raw)
                record.setdefault("web_receipts", {})[key] = digest(raw)
                save()
                return restored
            if envelope["request"] != request:
                raise CaseError("Web search receipt contains a different request")
            return restore_passages(
                envelope, cutoff, self.directory, self.task.question
            )

        return search
