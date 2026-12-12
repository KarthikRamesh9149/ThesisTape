"""Remove the fiscal labels from six development queries. Reopen originals only after selection."""

import hashlib
from pathlib import Path

from scripts.research_desk_agent import Search
from scripts.sol_baseline import json_bytes

from ..__main__ import offline
from ..evidence import ROOT, select
from ..gateway import PublicGateway
from ..workflow import Task
from .filing_quarter_study import ISSUERS, hits, original_facts


def measure(folder):
    def http(url, *, max_bytes):
        key = hashlib.sha256(url.encode()).hexdigest()
        path = folder / "transport" / (key + ".json")
        if (
            path.with_suffix(".url").read_text() != url
            or path.stat().st_size > max_bytes
        ):
            raise ValueError("Unbound SEC response")
        return path.read_bytes()

    results = []
    for case, issuer, label, cutoff, filed, source in ISSUERS:
        query = f"What were {issuer}’s latest reported quarterly diluted earnings per share and total assets?"
        gateway = PublicGateway(Task(query, cutoff), folder, folder, http=http)
        job = Search(query=query, titles=[issuer], filing_terms="")
        pool = gateway._quarterly_filing(job, cutoff)
        writer = [p.public() for p in select(pool, [query], cutoff).values()]
        if any(p.available > cutoff for p in pool):
            raise ValueError("Future SEC filing")
        cik, accession, _ = source.split("/")
        original = folder / "original-documents" / (case + ".htm")
        if (
            original.with_suffix(".url").read_text()
            != "https://www.sec.gov/Archives/edgar/data/" + source
        ):
            raise ValueError("Wrong source")
        end, facts = original_facts(original.read_bytes(), cik, label)
        results.append(
            {
                "case": case,
                "query": query,
                "cutoff": cutoff,
                "original_sha256": hashlib.sha256(original.read_bytes()).hexdigest(),
                "facts": hits(writer, facts, end, filed, cutoff, cik, accession),
                "pages_in_writer": len(writer),
                "available": sorted({p.available for p in pool}),
            }
        )
    return {
        "queries": results,
        "matched": sum(len(r["facts"]) for r in results),
        "possible": len(results) * 2,
    }


if __name__ == "__main__":
    offline()
    print(
        json_bytes(
            measure(Path(ROOT.parents[1] / "runs/financegym-v2/fiscal-quarters"))
        ).decode(),
        end="",
    )
