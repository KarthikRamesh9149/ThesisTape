"""Check management explanations in quarterly writer packets against the original six filings."""

import argparse
import hashlib
import re
from pathlib import Path
from xml.etree import ElementTree

from scripts.research_desk_agent import Search
from scripts.sol_baseline import json_bytes

from ..evidence import select
from ..gateway import PublicGateway
from ..workflow import Task
from .filing_quarter_study import ISSUERS

# Engineering regression witnesses. The research gateway sees the question and issuer only.
QUESTIONS = {
    "apple": (
        "what did the December quarter report say about iPhone and Mac net sales?",
        ("net sales of iPhone", "Mac net sales were relatively flat"),
    ),
    "microsoft": (
        "what drove Azure and other cloud services revenue growth in the quarter?",
        ("grew 31% driven by growth in our consumption-based services",),
    ),
    "nvidia": (
        "what drove second-quarter Data Center revenue and demand for Hopper?",
        ("demand for our Hopper GPU computing platform",),
    ),
    "costco": (
        "why did net sales rise and how did comparable sales and new warehouses contribute?",
        ("increase in comparable sales", "24 net new warehouses"),
    ),
    "walmart": (
        "how did comparable sales and eCommerce contribute to growth in the Walmart U.S. segment?",
        ("contributed approximately 2.9% to comparable sales",),
    ),
    "home-depot": (
        "how did higher interest rates and large discretionary projects affect demand during the fiscal second quarter?",
        ("high interest rate environment pressuring home improvement demand",),
    ),
}


def verify(cache):
    results = []
    for case, issuer, fiscal_label, cutoff, _, source in ISSUERS:
        secondary, witnesses = QUESTIONS[case]
        original = "https://www.sec.gov/Archives/edgar/data/" + source
        html = cache / "original-documents" / (case + ".htm")
        if html.with_suffix(".url").read_text() != original:
            raise ValueError("Cache lacks the registered original")
        raw = html.read_bytes()

        def http(url, *, max_bytes, expected=original, raw=raw):
            if url.startswith("https://www.sec.gov/Archives/"):
                if url != expected:
                    raise ValueError("Gateway requested a different filing")
                response = raw
            else:
                file = (
                    cache
                    / "transport"
                    / (hashlib.sha256(url.encode()).hexdigest() + ".json")
                )
                if file.with_suffix(".url").read_text() != url:
                    raise ValueError("Unknown official data URL")
                response = file.read_bytes()
            if len(response) > max_bytes:
                raise ValueError("Cached response exceeds transport cap")
            return response

        question = f"In {fiscal_label}, {secondary}"
        g = PublicGateway(Task(question, cutoff), cache, cache, http=http)
        pool = g._quarterly_filing(
            Search(query=question, titles=[issuer], filing_terms=""), cutoff
        )
        selection = select(pool, [question], cutoff)
        writer = [
            p
            for p in selection.values()
            if p.kind == "sec_filing"
            and p.edition == original
            and p.available <= cutoff
        ]
        xml = ElementTree.fromstring(
            re.sub(rb"(?is)<script\b[^>]*>.*?</script\s*>", b"", raw)
        )
        original_text = " ".join("".join(xml.itertext()).split())
        evidence = []
        for w in witnesses:
            if w not in original_text:
                raise ValueError(f"Missing witness in original filing for {issuer}")
            citation = next((p.url for p in writer if w in p.text), None)
            evidence.append({"witness": w, "writer_citation": citation})
        results.append(
            {
                "issuer": issuer,
                "question": question,
                "cutoff": cutoff,
                "original_url": original,
                "management_passages_selected": len(writer),
                "items": evidence,
            }
        )
    marks = [
        int(item["writer_citation"] is not None)
        for row in results
        for item in row["items"]
    ]
    return {
        "unit": "Selected explanatory passage from the original issuer report; supplied issuer name, no supplied filing URL",
        "requested": len(marks),
        "found": sum(marks),
        "results": results,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cache", type=Path)
    print(json_bytes(verify(cli.parse_args().cache)).decode(), end="")
