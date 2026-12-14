"""Probe the public research gateway on two non-benchmark U.S. trade policy questions."""

import argparse
import json
from pathlib import Path

from scripts.research_desk_agent import Search
from scripts.sol_baseline import json_bytes

from ..evidence import find_primary, select
from ..web_session import WebSession
from ..workflow import Task

CASES = (
    (
        "aluminum",
        "2025-03-11",
        "How will the U.S. aluminum tariff affect imports of aluminum articles?",
        "When does the aluminum tariff take effect and what duty rate applies?",
        {"rate": ["25%", "25 percent"], "effective": ["March 12, 2025"]},
    ),
    (
        "chips",
        "2025-01-20",
        "What changes did US export controls on advanced computing semiconductors impose on manufacturers?",
        "What due diligence requirements apply to advanced computing semiconductor manufacturers?",
        {
            "customer checks": ["new customers are appropriately"],
            "regulated actors": ["outsourced semiconductor assembly and test"],
        },
    ),
)


def run(directory):
    result = []
    for name, cutoff, question, query, witnesses in CASES:
        task = Task(question, cutoff)
        session = WebSession(task, directory / name)
        binding = directory / (name + ".json")
        record = (
            json.loads(binding.read_bytes())
            if binding.is_file()
            else {"ticket": task.public(), "corpus_sha256": session.policy}
        )
        rows = session.bind(
            record, lambda path=binding, row=record: path.write_bytes(json_bytes(row))
        )([Search(query=query, titles=[], filing_terms="")], cutoff)
        initial = select(rows, [question, query], cutoff)
        visible = [
            *initial.values(),
            *find_primary(initial, rows, question, cutoff).values(),
        ]
        official = [
            p
            for p in visible
            if p.edition.startswith("https://www.govinfo.gov/content/pkg/FR-")
        ]
        result.append(
            {
                "topic": name,
                "cutoff": cutoff,
                "question": question,
                "search": query,
                "all_editions": len({p.edition for p in rows}),
                "visible_editions": len({p.edition for p in visible}),
                "official_pages_visible": sorted({p.url for p in official}),
                "cutoff_observed": all(p.available <= cutoff for p in rows),
                "witnesses": {
                    k: next(
                        (
                            {"url": p.url, "locator": p.locator}
                            for p in official
                            if any(w.casefold() in p.text.casefold() for w in options)
                        ),
                        None,
                    )
                    for k, options in witnesses.items()
                },
            }
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    print(json.dumps(run(args.cache), indent=2))
