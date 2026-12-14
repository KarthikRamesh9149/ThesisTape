"""Search from an empty library, then score only original material visible to the writer."""

import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from scripts.focused_archive import facets
from scripts.research_desk_agent import Search
from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes

from ..__main__ import offline
from ..evidence import digest, find_primary, open_pages, select
from ..gateway import PublicGateway
from ..workflow import Task
from .checks import fixed_page_requests

ROOT = Path(__file__).parent
QUESTIONS = ROOT / "issuer-questions.json"


def fetch(folder, key, cutoff, question, title):
    directory = folder / ("web-" + key)
    directory.mkdir(exist_ok=True)
    gateway = PublicGateway(Task(question, cutoff), directory, directory)
    gateway.library = []
    pool = gateway([Search(query=question, titles=[title], filing_terms="")], cutoff)
    queries = facets(question) or [question]
    initial = select(pool, queries, cutoff)
    additional = open_pages(
        initial, pool, fixed_page_requests(initial, queries), cutoff
    )
    within = find_primary(initial, pool, question, cutoff)
    selected = dict.fromkeys(
        [*initial.values(), *additional.values(), *within.values()]
    )
    result = {
        "key": key,
        "cutoff": cutoff,
        "question": question,
        "title_hint": title,
        "health": gateway.health,
        "selected": [p.public() for p in selected],
    }
    publish(folder / (key + ".json"), json_bytes(result))


def grade(folder, questions):
    offline()
    rules = json.loads((ROOT / "issuer-witnesses.json").read_bytes())
    if set(rules) != {q[0] for q in questions}:
        raise ValueError("Question and evidence registers differ")
    results = {}
    for key, cutoff, question, title in questions:
        raw = (folder / (key + ".json")).read_bytes()
        case = json.loads(raw)
        if (case["key"], case["cutoff"], case["question"], case["title_hint"]) != (
            key,
            cutoff,
            question,
            title,
        ):
            raise ValueError("Search used a different assignment")
        witnesses = {}
        for label, spec in rules[key].items():
            found = []
            for clause in spec["requirements"]:
                match = None
                for p in case["selected"]:
                    if p["available"] > cutoff:
                        raise ValueError("A future passage reached the writer")
                    if (
                        p["publisher"] == spec["publisher"]
                        and urlsplit(p["edition"]).hostname in spec["hosts"]
                        and (m := re.search(clause, p["text"], re.IGNORECASE))
                    ):
                        match = {
                            "quote": m[0],
                            "url": p["url"],
                            "available": p["available"],
                            "locator": p["locator"],
                        }
                        break
                if match:
                    found.append(match)
            witnesses[label] = {
                "supported": len(found) == len(spec["requirements"]),
                "evidence": found,
            }
        results[key] = {"receipt_sha256": digest(raw), "facts": witnesses}
    return {
        "questions_sha256": digest(QUESTIONS.read_bytes()),
        "facts_supported": sum(
            f["supported"] for r in results.values() for f in r["facts"].values()
        ),
        "facts_tested": sum(len(r["facts"]) for r in results.values()),
        "cases": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("fetch", "grade"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--case")
    a = parser.parse_args()
    a.folder.mkdir(exist_ok=True, parents=True)
    questions = json.loads(QUESTIONS.read_bytes())
    if a.action == "fetch":
        if a.case and a.case not in {r[0] for r in questions}:
            parser.error("Unknown case")
        for row in questions:
            if not a.case or a.case == row[0]:
                fetch(a.folder, *row)
    else:
        if a.case:
            parser.error("Grade every registered question together")
        result = grade(a.folder, questions)
        publish(a.folder / "issuer-grades.json", json_bytes(result))
        print(
            f"{result['facts_supported']}/{result['facts_tested']} facts supported by primary passages"
        )


if __name__ == "__main__":
    main()
