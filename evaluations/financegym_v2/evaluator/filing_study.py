"""Compare two research registrations on every public FinanceBench question, holding PDF text fixed."""

import argparse
import gzip
import json
import random
import re
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache, partial
from importlib.metadata import version
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

from pypdf import PdfReader

from evaluations.financebench import corpus
from scripts.focused_archive import facets
from scripts.run_checkpoint import publish
from scripts.sol_baseline import json_bytes

from ..__main__ import offline
from ..evidence import digest, find_primary, open_pages, pdf_page_passages, select
from ..filing_context import expand_filing_context
from ..pilot import registration
from .benchmark_audit import blind_worker, cohort
from .checks import fixed_page_requests

TREE = "5f3e06339668d8d76f14bb99300563fb8d11bb9e1991fdda1c232d6ffba6099e"
QUESTIONS = "a5a2aa673e573e55675fc3c0f9aa38c1cf59d2abc91edb077534f71f10a71877"
SPLITS = ("prior_24", "other_questions_same_companies", "new_companies")
BASE_REGISTRATION = "25e808f329ba2e0c5de01d8e147acf7627f8d9669cf25ec4f177da713a19ea76"


def checked(path, sha):
    data = path.read_bytes()
    if digest(data) != sha:
        raise ValueError(f"File differs from registration: {path.name}")
    return data


def extract(item, folder):
    name, blob = item
    path = "pdfs/" + name + ".pdf"
    raw = corpus.original(path, {path: blob})
    reader = PdfReader(BytesIO(raw))
    # Preserve both real extraction modes. The selection arms use their own production chunker.
    pages = [
        [page.extract_text() or "", page.extract_text(extraction_mode="layout") or ""]
        for page in reader.pages
    ]
    data = gzip.compress(json_bytes(pages), compresslevel=2, mtime=0)
    sha = digest(data)
    publish(folder / (sha + ".json.gz"), data)
    return name, {"source_sha256": digest(raw), "text_sha256": sha, "pages": len(pages)}


def prepare(folder):
    tree = {
        r["path"]: r
        for r in json.loads(checked(corpus.CACHE / "frozen-tree.json", TREE))["tree"]
    }
    records = map(
        json.loads,
        checked(
            corpus.CACHE / "financebench_open_source.jsonl", QUESTIONS
        ).splitlines(),
    )
    prior = cohort()["cases"]
    ids = {r["case_id"] for r in prior}
    companies = {r["company"] for r in prior}
    tasks = []
    for r in records:
        cid = r["financebench_id"]
        split = (
            SPLITS[0]
            if cid in ids
            else SPLITS[1]
            if r["company"] in companies
            else SPLITS[2]
        )
        tasks.append(
            {
                "case": cid,
                "doc": r["doc_name"],
                "question": r["question"],
                "company": r["company"],
                "split": split,
                "type": r["question_type"],
            }
        )
    if len({r["case"] for r in tasks}) != 150 or Counter(
        r["split"] for r in tasks
    ) != dict(zip(SPLITS, (24, 104, 22))):
        raise ValueError("The registered FinanceBench population changed")
    docs = sorted({r["doc"] for r in tasks})
    with ProcessPoolExecutor(max_workers=5) as pool:
        texts = dict(
            pool.map(
                partial(extract, folder=folder),
                [(k, tree["pdfs/" + k + ".pdf"]) for k in docs],
            )
        )
    publish(
        folder / "inputs.json",
        json_bytes(
            {
                "tasks": tasks,
                "texts": texts,
                "pypdf": version("pypdf"),
                "revision": corpus.REV,
            }
        ),
    )


class ExtractedPage:
    def __init__(self, plain, layout):
        self.plain = plain
        # Both chunkers interpret two or more padding spaces as one column boundary and
        # normalize whitespace before returning passages. Preserve line breaks and boundaries.
        self.layout = re.sub(r" {3,}", "  ", layout)

    def extract_text(self, extraction_mode="plain"):
        return {"plain": self.plain, "layout": self.layout}[extraction_mode]


def rank_document(group, folder):
    key, doc, rows = group
    pages = json.loads(
        gzip.decompress(
            checked(folder / (doc["text_sha256"] + ".json.gz"), doc["text_sha256"])
        )
    )
    url = corpus.BASE + quote("pdfs/" + key + ".pdf")
    company = rows[0]["company"]
    pool = [
        passage
        for i, pair in enumerate(pages, 1)
        for passage in pdf_page_passages(
            key.replace("_", " "),
            url,
            company,
            corpus.AVAILABLE[:10],
            i,
            ExtractedPage(*pair),
        )
    ]
    records = []
    for row in rows:
        question = row["question"]
        queries = facets(question) or [question]
        cut = corpus.CUTOFF[:10]
        initial = select(pool, queries, cut)
        extra = [
            *open_pages(
                initial, pool, fixed_page_requests(initial, queries), cut
            ).values(),
            *find_primary(initial, pool, question, cut).values(),
        ]
        first = list(initial.values())
        full = list(dict.fromkeys(first + extra))
        packet = {f"P{i}": p for i, p in enumerate(full, 1)}
        full = list(expand_filing_context(packet, pool, question, cut).values())

        def measure(items):
            return {
                "pages": sorted({int(p.locator[3:]) for p in items}),
                "chars": sum(len(p.text) for p in items),
            }

        texts = defaultdict(list)
        for passage in full:
            texts[passage.locator[3:]].append(passage.text)
        records.append(
            {
                "case": row["case"],
                "first": measure(first),
                "expanded": measure(full),
                "texts": dict(texts),
            }
        )
    return records


def rank(folder, output, split):
    offline()
    raw = (folder / "inputs.json").read_bytes()
    inputs = json.loads(raw)
    if inputs["revision"] != corpus.REV or inputs["pypdf"] != version("pypdf"):
        raise ValueError("Unexpected release or PDF extractor")
    selected = [r for r in inputs["tasks"] if split == "all" or r["split"] == split]
    groups = defaultdict(list)
    for r in selected:
        groups[r["doc"]].append(r)
    reg = registration()
    with ProcessPoolExecutor(max_workers=5, initializer=blind_worker) as workers:
        blocks = workers.map(
            partial(rank_document, folder=folder),
            [(k, inputs["texts"][k], rows) for k, rows in sorted(groups.items())],
        )
        rows = sorted((r for group in blocks for r in group), key=lambda r: r["case"])
    if registration() != reg:
        raise ValueError("Candidate changed during selection")
    publish(
        output,
        json_bytes(
            {"registration": reg, "inputs_sha256": digest(raw), "selection": rows}
        ),
    )


def shingles(text, n):
    sequence = re.findall(r"[^\W_]+", text.casefold())
    return {tuple(sequence[i : i + n]) for i in range(len(sequence) - n + 1)}


def witness_hit(reference, snippets):
    words = re.findall(r"[^\W_]+", reference.casefold())
    if not words:
        return False
    n = min(5, len(words))
    expected = shingles(reference, n)
    seen = set().union(*(shingles(t, n) for t in snippets))
    return len(expected & seen) >= 0.5 * len(expected)


def margin_example(texts, question, edition):
    """Check the previously reported Best Buy failure using only each arm's saved writer excerpts."""
    from .. import calculations as math_tools
    from ..workflow import Claim, Task, compile_claim

    series = r"\s*\$\s*([\d,]+)\s*\$\s*([\d,]+)\s*\$\s*([\d,]+)"
    for page, snippets in texts.items():
        if not any(re.search(r"2017.{0,38}2016.{0,38}2015", s) for s in snippets):
            continue
        packet = {
            f"P{i}": {"text": s, "edition": edition, "proof": {"locator": "p. " + page}}
            for i, s in enumerate(snippets, 1)
        }
        refs, inputs = [], []
        for label in (
            r"net earnings attributable to Best Buy Co., Inc\. shareholders",
            r"\brevenue",
        ):
            hit = next(
                (
                    (key, m)
                    for key, row in packet.items()
                    if (m := re.search(label + series, row["text"], re.IGNORECASE))
                ),
                None,
            )
            if hit is None:
                break
            pid, m = hit
            refs.append({"passage": pid, "quote": m[0]})
            inputs.append([pid + ":" + number for number in m.groups()])
        if len(inputs) != 2:
            continue
        operations = [
            {
                "operator": "ratio_percent",
                "metric": "Annual net margin",
                "unit": "percent",
                "left": left,
                "right": right,
            }
            for left, right in zip(*inputs, strict=True)
        ]
        operations.append(
            {
                "operator": "mean",
                "metric": "Average net margin",
                "inputs": ["C1", "C2", "C3"],
            }
        )
        plan = math_tools.Plan.model_validate({"operations": operations})
        values, errors = math_tools.compile_plan(plan.operations, packet, None)
        if errors:
            raise ValueError(errors)
        display = math_tools.for_display(question, values)
        claim = Claim.model_validate(
            {
                "mode": "fact",
                "text": "The average net profit margin was {{C4}}%.",
                "citations": refs,
            }
        )
        checked = compile_claim(
            claim, Task(question, corpus.CUTOFF[:10]), packet, display
        )
        return {
            "page": int(page),
            "original_rows": [r["quote"] for r in refs],
            "fiscal_years": [2017, 2016, 2015],
            "annual_margins_percent": [values[f"C{i}"]["value"] for i in range(1, 4)],
            "rounded_percent": display["C4"]["value"],
            "checked_sentence": checked["text"],
        }
    return None


def payout_example(texts, question, edition):
    """Exercise the printed distribution and attributable-income operands on saved writer pages."""
    from .. import calculations, operand_units

    packet = {}
    for page, snippets in texts.items():
        for snippet in snippets:
            packet[f"P{len(packet) + 1}"] = {
                "edition": edition,
                "locator": "p. " + page,
                "text": snippet,
            }
    cash = earnings = None
    for key, passage in packet.items():
        text = passage["text"]
        if not cash and (m := operand_units.DIVIDEND_PAYMENT.search(text + " ")):
            n = next(operand_units.NUMBER.finditer(m[1].strip()), None)
            if n:
                cash = key, n[0], m[0].strip()
        if not earnings and (
            m := re.search(
                r"net income attributable to (?:shareowners|shareholders|stockholders)[^$\d]{0,70}\$?\s*([\d,]+)",
                text,
                re.IGNORECASE,
            )
        ):
            earnings = key, m[1], m[0]
    if not cash or not earnings:
        return None
    plan = calculations.Plan(
        operations=[
            {
                "operator": "absolute",
                "metric": "Cash dividends paid",
                "unit": "millions",
                "left": cash[0] + ":" + cash[1],
                "right": None,
            },
            {
                "operator": "divide",
                "metric": "Dividend payout ratio",
                "unit": "ratio",
                "left": "C1",
                "right": earnings[0] + ":" + earnings[1],
            },
        ]
    )
    results, errors = calculations.compile_plan(plan.operations, packet, None)
    if errors:
        raise ValueError(errors)
    return {
        "cash_row": cash[2],
        "earnings_row": earnings[2],
        "locators": [packet[cash[0]]["locator"], packet[earnings[0]]["locator"]],
        "rounded_ratio": calculations.for_display(question, results)["C2"]["value"],
    }


def compare(folder, baseline, candidate, output, split):
    offline()
    a, b = (json.loads(path.read_bytes()) for path in (baseline, candidate))
    raw = (folder / "inputs.json").read_bytes()
    if (
        a["registration"] != BASE_REGISTRATION
        or b["registration"] != registration()
        or not a["inputs_sha256"] == b["inputs_sha256"] == digest(raw)
    ):
        raise ValueError("Different materials or unregistered selection")
    inputs = json.loads(raw)
    tasks = {
        r["case"]: r for r in inputs["tasks"] if split == "all" or r["split"] == split
    }
    arms = [
        {r["case"]: r for r in rows["selection"] if r["case"] in tasks}
        for rows in (a, b)
    ]
    if not all(rows.keys() == tasks.keys() for rows in arms):
        raise ValueError("Selection does not cover all registered questions")
    keys = {
        r["financebench_id"]: r
        for r in map(
            json.loads,
            checked(
                corpus.CACHE / "financebench_open_source.jsonl", QUESTIONS
            ).splitlines(),
        )
    }

    @lru_cache(maxsize=12)
    def source_pages(doc):
        sha = inputs["texts"][doc]["text_sha256"]
        return json.loads(gzip.decompress(checked(folder / (sha + ".json.gz"), sha)))

    groups = defaultdict(list)
    for cid, task in tasks.items():
        refs = keys[cid]["evidence"]
        if not refs or any(r["doc_name"] != task["doc"] for r in refs):
            raise ValueError("Reference outside the supplied issuer document")
        gold = {int(r["evidence_page_num"]) + 1 for r in refs}
        record = {
            "case": cid,
            "company": task["company"],
            "split": task["split"],
            "refs": len(gold),
        }
        for name, arm in zip(("previous", "revised"), arms, strict=True):
            first, exp = (arm[cid][s] for s in ("first", "expanded"))
            pages = set(exp["pages"])
            if not (
                set(first["pages"]) <= pages
                and (pages | gold)
                <= set(range(1, inputs["texts"][task["doc"]]["pages"] + 1))
            ):
                raise ValueError("Page outside original or missing first selection")
            record[name] = {
                "all_text_witnesses": int(
                    all(
                        witness_hit(
                            ref["evidence_text"],
                            arm[cid]["texts"].get(
                                str(int(ref["evidence_page_num"]) + 1), []
                            ),
                        )
                        for ref in refs
                    )
                ),
                # Evaluator-only ceiling: how many reference sets could be matched if the
                # researcher could read the full original pages it actually selected?
                "full_page_text_ceiling": int(
                    gold <= pages
                    and all(
                        witness_hit(
                            ref["evidence_text"],
                            [
                                *source_pages(task["doc"])[
                                    int(ref["evidence_page_num"])
                                ],
                                *arm[cid]["texts"].get(
                                    str(int(ref["evidence_page_num"]) + 1), []
                                ),
                            ],
                        )
                        for ref in refs
                    )
                ),
                "all": int(gold <= pages),
                "any": int(bool(gold & pages)),
                "pages": len(gold & pages),
                "initial_pages": len(gold & set(first["pages"])),
                "chars": exp["chars"],
            }
        groups[task["split"]].append(record)

    def summary(rows):
        companies = sorted({r["company"] for r in rows})
        differences = [
            [
                r["revised"]["all"] - r["previous"]["all"]
                for r in rows
                if r["company"] == k
            ]
            for k in companies
        ]
        rng = random.Random(271828)
        draws = []
        for _ in range(3000):
            sample = rng.choices(differences, k=len(differences))
            draws.append(sum(map(sum, sample)) / sum(map(len, sample)))
        draws.sort()
        return {
            "cases": len(rows),
            "companies": len(companies),
            "references": sum(r["refs"] for r in rows),
            "paired_change_interval_by_issuer": [
                round(draws[74], 3),
                round(draws[2924], 3),
            ],
            **{
                a: {s: sum(r[a][s] for r in rows) for s in rows[0][a]}
                for a in ("previous", "revised")
            },
        }

    result = {
        "control": a["registration"],
        "candidate": b["registration"],
        "inputs_sha256": digest(raw),
        "selection_sha256": [digest(p.read_bytes()) for p in (baseline, candidate)],
        "groups": {g: summary(rows) for g, rows in groups.items()},
        "overall": summary([r for rows in groups.values() for r in rows]),
        "rows": sorted(
            (r for rows in groups.values() for r in rows), key=lambda r: r["case"]
        ),
        "model_api_calls": 0,
    }
    example = "financebench_id_02608"
    if example in tasks:
        answers = [
            margin_example(
                arm[example]["texts"], tasks[example]["question"], tasks[example]["doc"]
            )
            for arm in arms
        ]
        answer = keys[example]["answer"]
        result["best_buy_development_check"] = {
            "case": example,
            "public_reference": answer,
            "previous": answers[0],
            "revised": answers[1],
            "revised_matches_reference": bool(
                answers[1] and answers[1]["rounded_percent"] + "%" == answer
            ),
        }
    payout = "financebench_id_06272"
    if payout in tasks:
        task = tasks[payout]
        result["payout_development_check"] = payout_example(
            arms[1][payout]["texts"], task["question"], task["doc"]
        )
    publish(output, json_bytes(result))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("prepare", "rank", "compare"))
    p.add_argument("folder", type=Path)
    p.add_argument("--split", choices=("all", *SPLITS), default="all")
    p.add_argument("--output", type=Path)
    p.add_argument("--baseline", type=Path)
    p.add_argument("--candidate", type=Path)
    a = p.parse_args()
    a.folder.mkdir(parents=True, exist_ok=True)
    if a.action == "prepare":
        prepare(a.folder)
    elif not a.output or (a.action == "compare" and not (a.baseline and a.candidate)):
        p.error(
            "Both steps need --output; compare also needs --baseline and --candidate."
        )
    elif a.action == "rank":
        rank(a.folder, a.output, a.split)
    else:
        compare(a.folder, a.baseline, a.candidate, a.output, a.split)


if __name__ == "__main__":
    main()
