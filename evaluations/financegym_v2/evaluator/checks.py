"""Operator-only verification and scoring materials. The research module never imports this module."""

import json
from collections import Counter
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader

from ..evidence import CACHE, ROOT, clean, day, digest, editions, pdf_passages

HERE = Path(__file__).resolve().parent


def verify_pilot(cache=CACHE):
    outcomes = json.loads((HERE / "editions.json").read_bytes())
    material = editions()
    linked = {r["id"]: r for r in material + outcomes}
    if len(linked) != len(material) + len(outcomes) or {
        r["sha256"] for r in material
    } & {r["sha256"] for r in outcomes}:
        raise ValueError("Outcome edition is present in the agent library")
    tasks = {r["id"]: r for r in json.loads((ROOT / "pilot-cases.json").read_bytes())}
    criteria = json.loads((HERE / "criteria.json").read_bytes())
    later = json.loads((HERE / "outcomes.json").read_bytes())
    if set(criteria) != set(tasks) or set(later) != set(tasks):
        raise ValueError("Unmatched pilot rubric")
    n = 0
    for name, grade in criteria.items():
        for k, item in [("pre", x) for x in grade] + [("post", later[name])]:
            sid, page, witness = item[:3]
            row = linked[sid]
            future = day(row["available"]) > day(tasks[name]["cutoff"])
            if future != (k == "post") or (row in outcomes) != future:
                raise ValueError("Wrong side of cutoff for criterion")
            raw = (cache / (row["sha256"] + ".pdf")).read_bytes()
            pdf_passages(row, raw)
            if clean(witness) not in clean(
                PdfReader(BytesIO(raw)).pages[page - 1].extract_text()
            ):
                raise ValueError(f"Unresolved {name} {k} witness, page {page}")
            n += 1
    return {
        "cases": len(tasks),
        "pre_witnesses": n - len(tasks),
        "future_witnesses": len(tasks),
        "agent_editions": len(material),
        "evaluator_editions": len(outcomes),
    }


def fixed_page_requests(picks, queries):
    """Use the original offline diagnostic's three page opens, in stable rank order."""
    from ..workflow import OpenPage

    counts = Counter(p.url for p in picks.values())
    pages = {}
    for pid, p in picks.items():
        if p.kind == "publisher_pdf":
            pages.setdefault(p.url, pid)
    ranked = sorted(pages, key=lambda url: -counts[url])
    return [
        OpenPage(passage=pages[url], find=q[:240])
        for url, q in zip(ranked[:3], queries)
    ]


def pilot_retrieval(cache=CACHE):
    """Freeze both stages of question-only selection before opening historical criteria."""
    from scripts.focused_archive import facets

    from ..evidence import find_primary, local_passages, open_pages, select

    tasks = json.loads((ROOT / "pilot-cases.json").read_bytes())
    packets = {}
    for t in tasks:
        cutoff, question = t["cutoff"], t["question"]
        library = local_passages(cutoff, cache)
        queries = facets(question) or [question]
        initial = select(library, queries, cutoff)
        primary = find_primary(initial, library, question, cutoff)
        reopened = open_pages(
            initial, library, fixed_page_requests(initial, queries), cutoff
        )
        first = [*initial.values(), *primary.values()]
        packets[t["id"]] = (first, [*first, *reopened.values()])
    urls = {row["id"]: row["url"] for row in editions()}
    criteria = json.loads((HERE / "criteria.json").read_bytes())
    counts = [0, 0]
    for cid, items in criteria.items():
        for sid, page, witness, _ in items:
            for i, material in enumerate(packets[cid]):
                counts[i] += any(
                    p.edition == urls[sid]
                    and p.locator == f"p. {page}"
                    and clean(witness).casefold() in clean(p.text).casefold()
                    for p in material
                )
    return {
        "cases": len(packets),
        "pre_witnesses": sum(len(items) for items in criteria.values()),
        "selected_pre_witnesses": counts[0],
        "with_fixed_page_opens": counts[1],
        "method": "question clauses and original-page search, followed by the fixed page-opening policy from the earlier regression replay",
    }


def blind_packets(results, key):
    """Send graders anonymized, shuffled pairs; keep allocation key in a separate file."""
    import hashlib
    import hmac

    from ..pilot import schedule
    from ..workflow import release

    cases = {(r["case"], r["arm"]): r for r in schedule()}
    if set(results) != set(cases) or not isinstance(key, bytes) or len(key) < 16:
        raise ValueError(
            "Blind grading requires eight outputs and a private randomization key"
        )
    public, allocation = {}, {}
    for (cid, arm), result in results.items():
        token = hmac.new(key, f"{cid}/{arm}".encode(), hashlib.sha256).hexdigest()[:20]
        ticket = cases[cid, arm]
        if result["state"] in {"complete", "qualified"} and (
            result["question"],
            result["cutoff"],
        ) != (
            ticket["question"],
            ticket["cutoff"],
        ):
            raise ValueError("A memo belongs to a different paired question")
        memo = release(result) if result["state"] in {"complete", "qualified"} else ""
        public[token] = {
            "question": ticket["question"],
            "cutoff": ticket["cutoff"],
            "memo": memo,
        }
        allocation[token] = {"case": cid, "arm": arm, "status": result["state"]}
    return dict(sorted(public.items())), allocation


def regressions(cache=CACHE):
    import zipfile

    from scripts.focused_archive import facets

    from ..evidence import (
        archived_passages,
        find_primary,
        local_passages,
        open_pages,
        select,
    )
    from ..history import RESULTS

    marks = json.loads((HERE / "regressions.json").read_bytes())
    catalog = {r["id"]: r["url"] for r in editions()}
    result = {}
    for archive in sorted(RESULTS.glob("receipts-*.zip")):
        with zipfile.ZipFile(archive) as z:
            for task_id, case in marks.items():
                prefix = f"{task_id}/primary/"
                if prefix + "result.json" not in z.namelist():
                    continue
                prior = json.loads(z.read(prefix + "result.json"))
                cutoff = prior["cutoff"]
                sources = local_passages(cutoff, cache)
                archive_sources = []
                for n in z.namelist():
                    if n.startswith(prefix + "searches/"):
                        archive_sources.extend(
                            archived_passages(json.loads(z.read(n))["body"], cutoff)
                        )
                # Reuse the original model's research queries, never the evaluator's witnesses or expected answers.
                queries = facets(prior["question"]) + [
                    s["query"] for s in prior["searches"]
                ]
                picks = select(sources + archive_sources, queries, cutoff)
                # Fixed, question-only open policy for the zero-generation diagnostic.
                # Prioritize a release page already selected by the search, then spend the remaining
                # page opens on distinct relevant pages in the same query order.
                opens = fixed_page_requests(
                    picks, [s["query"] for s in prior["searches"]]
                )
                added = open_pages(picks, sources + archive_sources, opens, cutoff)
                targeted = find_primary(
                    picks, sources + archive_sources, prior["question"], cutoff
                )
                answers = {}
                for sid, quote in case["targets"]:

                    def witness(p, sid=sid, quote=quote):
                        return (
                            p.edition == catalog[sid]
                            and clean(quote).casefold() in p.text.casefold()
                        )

                    if not any(witness(p) for p in sources):
                        raise ValueError(
                            f"Missing registered original in {case['name']}: {quote}"
                        )
                    answers[quote] = {
                        "first_pass": any(witness(p) for p in picks.values()),
                        "selected": any(
                            witness(p)
                            for p in (
                                *picks.values(),
                                *added.values(),
                                *targeted.values(),
                            )
                        ),
                        "v1_writer": any(
                            quote.casefold() in p["text"].casefold()
                            for p in prior["evidence"].values()
                        ),
                    }
                result[case["name"]] = {
                    "question": prior["question"],
                    "cutoff": cutoff,
                    "witnesses": answers,
                    "passages": len(picks),
                    "edition_count": len({p.edition for p in picks.values()}),
                }
    if len(result) != len(marks):
        raise ValueError("Missing registered regression")
    return result


def transfer(split="development"):
    """Measure answer-evidence recall on a frozen external-case split. Gold never enters ranking."""
    import io
    import zipfile
    from urllib.parse import urlsplit

    from evaluations.paired import corpus
    from scripts.focused_archive import facets

    from ..evidence import Passage, find_primary, page_chunks, select

    root = ROOT.parent / "paired"
    lock = corpus.read_json(root / "freeze.json")
    if split not in {"development", "blind"}:
        raise ValueError("Unknown transfer split")
    packet = (
        "development-sources.zip"
        if split == "development"
        else "evaluator/blind-inputs.zip"
    )
    raw = corpus.checked_file(root, lock, packet)
    gold_raw = corpus.checked_file(root, lock, f"evaluator/{split}-grading.zip")
    scores = []
    with (
        zipfile.ZipFile(io.BytesIO(raw)) as z,
        zipfile.ZipFile(io.BytesIO(gold_raw)) as grading,
    ):
        cases = json.loads(
            corpus.checked_file(root, lock, "development.json")
            if split == "development"
            else z.read("inputs.json")
        )
        grade = json.loads(grading.read("asof.json"))
        for c in cases:
            library = []
            urls = {}
            for s in c["sources"]:
                data = z.read(corpus.pdf_name(s))
                if digest(data) != s["sha256"] or day(s["published"]) > day(
                    c["cutoff"][:10]
                ):
                    raise ValueError("Invalid transfer source")
                urls[s["id"]] = s["url"]
                for i, page in enumerate(PdfReader(io.BytesIO(data)).pages, 1):
                    for excerpt in page_chunks(page):
                        library.append(
                            Passage(
                                s["title"],
                                s["url"] + f"#page={i}",
                                s["url"],
                                urlsplit(s["url"]).hostname,
                                s["published"],
                                "publisher_pdf",
                                f"p. {i}",
                                excerpt,
                            )
                        )
            q = c["question"]
            selected = select(library, facets(q) or [q], c["cutoff"][:10])
            extra = find_primary(selected, library, q, c["cutoff"][:10])
            context = list(selected.values()) + list(extra.values())
            facts = grade["cases"][c["case_id"]]["facts"]
            hits = 0
            for fact in facts:
                # Every required anchor must occur on its registered source page, possibly in adjacent excerpts.
                def resolved(ref, context=context, urls=urls):
                    texts = [
                        corpus.normalized(p.text)
                        for p in context
                        if p.edition == urls[ref["source"]]
                        and p.locator == f"p. {ref['page']}"
                    ]
                    return all(
                        any(corpus.normalized(a) in t for t in texts)
                        for a in ref["anchors"]
                    )

                hits += all(resolved(ref) for ref in fact["citations"])
            scores.append(
                {
                    "case": c["case_id"],
                    "family": c["stratum"],
                    "criteria": len(facts),
                    "full_witness_sets_retrieved": hits,
                }
            )
    return scores


def acceptance(result):
    history = result["history"]
    if result["model_api_calls"] != 0 or history["questions"] != 400:
        raise ValueError("Unexpected provider activity or incomplete replay")
    totals = history["totals"]
    if (totals["has_answer"], totals["has_outlook"], totals["lost_with_evidence"]) != (
        294,
        280,
        85,
    ):
        raise ValueError("Wrong historical population")
    if totals["late_candidate_matched_limits"] < totals["late_legacy"]:
        raise ValueError(
            "Matched-budget late-edition reach fell below the historical control"
        )
    known = result["known_cases"]
    targets = [v for c in known.values() for v in c["witnesses"].values()]
    if len(targets) != 10 or not all(v["selected"] for v in targets):
        raise ValueError("An original financial witness failed to reach the writer")
    if (
        result["pilot_provenance"]["pre_witnesses"] != 12
        or result["pilot_provenance"]["future_witnesses"] != 4
        or result["pilot_question_only_retrieval"]["cases"] != 4
        or result["pilot_question_only_retrieval"]["pre_witnesses"] != 12
        or len(result["transfer"]) != 12
        or len(result["locked_transfer"]) != 24
    ):
        raise ValueError("Incomplete pilot or transfer populations")
    pilot_hits = result["pilot_question_only_retrieval"]
    if any(
        pilot_hits[k] != 12 for k in ("selected_pre_witnesses", "with_fixed_page_opens")
    ):
        raise ValueError("A registered pilot passage no longer reaches the writer")
    # Keep the original transfer denominators and the previously recorded evidence reach.
    for split, total, prior_hits in (("transfer", 36, 34), ("locked_transfer", 72, 69)):
        rows = result[split]
        if (
            sum(r["criteria"] for r in rows) != total
            or sum(r["full_witness_sets_retrieved"] for r in rows) < prior_hits
        ):
            raise ValueError("Frozen transfer evidence reach regressed")
    # These fixtures never grade a new report, reconcile a pending charge or
    # establish fresh authorisation. They cannot decide whether to launch.
    return {
        "eligible_for": "independent evidence review",
        "engineering_checks": "passed",
        "authorizes_spending": False,
        "paid_run_readiness": "not assessed by this offline check",
        "quality_score": "unmeasured",
        "confirmed_benchmark_win": False,
    }
