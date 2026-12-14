"""Offline replay of the production gateway when the original search returned no sources."""

import re
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError

from scripts.disney_hulu_case import read_saved_file
from scripts.sol_baseline import json_bytes

from .. import ownership, tenders
from ..evidence import digest
from ..gateway import PublicGateway
from ..web_session import WebSession
from .rehearsal import exercise, require


def inspect_rows(rows):
    """Describe visible transactions and tender language only after the author request is built."""
    trades, offer = [], []
    for p in rows:
        if p["kind"] == ownership.KIND:
            match = re.search(r"\. Code ([A-Z]) \(", p["text"])
            require(match, "Missing transaction classification")
            if any(r.search(p["title"]) for r in ownership.ROLE_NAMES):
                trades.append(
                    {
                        "role": "CEO"
                        if ownership.ROLE_NAMES[0].search(p["title"])
                        else "CFO",
                        "code": match[1],
                        "reported_price": "Reported price per unit:" in p["text"],
                        "forfeiture_note": "forfeit" in p["text"].casefold(),
                        "plan_checkbox_marked": "checkbox is marked" in p["text"],
                        "available": p["available"],
                        "edition": p["edition"],
                        "locator": p["locator"],
                        "text_sha256": digest(p["text"].encode()),
                    }
                )
        elif p["kind"] == tenders.KIND:
            offer.append(p)
    return {
        "officer_rows": trades,
        "offer_terms": [
            {
                "edition": p["edition"],
                "available": p["available"],
                "locator": p["locator"],
                "prices": sorted(
                    {v[0] for v in tenders.SHARE_PRICE.finditer(p["text"])}
                ),
                "text_sha256": digest(p["text"].encode()),
            }
            for p in offer
            if tenders.SHARE_PRICE.search(p["text"])
            or "waiting period" in p["text"].lower()
        ],
        "tender_text_matches": {
            term: any(term in p["text"].casefold() for p in offer)
            for term in (
                "poison pill",
                "negotiating",
                "rejected",
                "no assurance",
                "antitrust",
                "clearance",
                "waiting period",
                "early termination",
                "commitment letter",
                "several, but not joint",
                "subject solely",
            )
        }
        if offer
        else {},
    }


def recover(task, cache):
    """Use each search's own dates, request hashes, and original bytes. Never contact a service."""
    lookup_hashes = {}

    def transport(url, *, max_bytes):
        if not url.startswith(("https://www.sec.gov/", "https://data.sec.gov/")):
            raise URLError("No saved transport for this publisher")
        key = digest(url.encode())
        file = cache / key
        if not file.exists():
            raise URLError("No saved SEC response")
        raw = read_saved_file(file)
        require(len(raw) <= max_bytes, "Oversized SEC response")
        sha = digest(raw)
        require(
            lookup_hashes.setdefault(key, sha) == sha,
            "SEC response changed during replay",
        )
        return raw

    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        session = WebSession(task, directory)
        session.gateway = PublicGateway(task, directory, directory, http=transport)
        session.gateway.library = []
        record = {"corpus_sha256": session.policy, "ticket": task.public()}
        observed = []
        trial = exercise(
            task,
            [],
            [],
            lookup=session.bind(record, lambda: None),
            inspect_writer=observed.extend,
        )
        # Reopen solely from the committed search receipts. No discovery is
        # possible on the second pass, even if a saved transport file exists.
        replay = WebSession(task, directory)
        again = exercise(task, [], [], lookup=replay.bind(record))
        require(
            trial == again and replay.gateway is None,
            "Search or writer replay mismatch",
        )
        require(len(observed) == trial["writer_passages"], "Unobserved writer evidence")
        return trial, {
            "transport_reads": len(lookup_hashes),
            "transport_sha256": digest(json_bytes(lookup_hashes)),
            "search_receipts": record["web_receipts"],
            "replay_identical": True,
            **inspect_rows(observed),
        }
