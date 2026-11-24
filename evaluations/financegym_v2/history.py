"""Paired retrieval diagnostics over frozen original searches. Does not generate an answer."""

import json
import re
import zipfile
from collections import Counter, defaultdict

from scripts import research_desk_agent as core
from scripts import research_terms
from scripts.focused_archive import facets

from .evidence import ROOT, archived_passages, digest, select
from .workflow import Claim, Task, compile_claim

RESULTS = ROOT.parent / "financegym/results"
SUBMISSION = "5daeb98a17509bda30fa5f394ab3fc5ed440a22ceb1a407dbe0ff70165ab1057"


def analyze():
    manifest = json.loads((RESULTS / "manifest.json").read_bytes())
    raw = (RESULTS / "answers.jsonl").read_bytes()
    if digest(raw) != SUBMISSION:
        raise ValueError("Different published answers")
    reports = [json.loads(s) for s in raw.splitlines()]
    proof = json.loads((RESULTS / "audit.json").read_bytes())["tasks_audited"]
    if len(proof) != len(reports) or len(proof) != 400:
        raise ValueError("Incomplete historical cohort")
    by_id = {}
    for a, r in zip(proof, reports, strict=True):
        if digest(r["report"].encode()) != a["report_sha256"]:
            raise ValueError("Different report order")
        by_id[a["task_id"]] = r
    counts, rows = Counter(), []
    for filename, h in sorted(manifest["shards"].items()):
        archive = RESULTS / filename
        if digest(archive.read_bytes()) != h:
            raise ValueError("Changed historical receipts")
        with zipfile.ZipFile(archive) as z:
            groups = defaultdict(list)
            for name in z.namelist():
                ident, stage, namepart = name.split("/", 2)
                if stage == "primary":
                    groups[ident].append(namepart)
            for ident, members in sorted(groups.items()):
                rep = by_id[ident]
                task = Task(rep["question"], rep["cutoff"])

                def load(name, ident=ident):
                    return json.loads(z.read(f"{ident}/primary/{name}"))

                run = load("run.json")
                if (run["question"], run["cutoff"]) != (task.question, task.cutoff):
                    raise ValueError("Inconsistent recorded task")
                old = load("result.json") if "result.json" in members else {}
                lookups, complete = {}, []
                for n in sorted(members):
                    if n.startswith("searches/"):
                        s = load(n)["body"]
                        lookups[s["request"]["query"]] = s
                        complete.extend(archived_passages(s, task.cutoff))
                # Follow recorded execution order (not zip path or hash order).
                ordered = [s["query"] for s in old.get("searches", [])]
                queries = list(dict.fromkeys(ordered + sorted(lookups)))
                chosen = select(
                    complete,
                    list(dict.fromkeys(facets(task.question) + queries))
                    or [task.question],
                    task.cutoff,
                )
                legacy_passages = list(old.get("evidence", {}).values())
                matched = (
                    select(
                        complete,
                        list(dict.fromkeys(facets(task.question) + queries))
                        or [task.question],
                        task.cutoff,
                        limit=len(legacy_passages),
                        chars=sum(len(p["text"]) for p in legacy_passages),
                    )
                    if legacy_passages
                    else {}
                )
                picked = {p.edition for p in chosen.values()}
                original = {
                    p["url"].partition("#:~:text=")[0]
                    for p in old.get("evidence", {}).values()
                }
                tail = set()
                if len(ordered) >= 3:
                    editions = [
                        {
                            s["url"].partition("#:~:text=")[0]
                            for s in lookups[q]["sources"]
                        }
                        for q in ordered
                    ]
                    tail = set.union(*editions[2:]) - set.union(*editions[:2])
                has_answer = "\n## Answer\n" in rep["report"]
                has_outlook = "\n## Outlook\n" in rep["report"]
                drafted = []
                try:
                    draft = json.loads(run["calls"]["lead.memo"]["output"])
                    drafted = [
                        core.Paragraph.model_validate(p)
                        for p in draft["paragraphs"]
                        if p["section"] == "Answer"
                    ]
                except (ValueError, KeyError):
                    pass
                survived = tested = baseline_valid = 0
                if drafted and not has_answer and old.get("evidence"):
                    # Original texts and citations only. Preserve complete independent sentences for a later semantic review.
                    for p in drafted:
                        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", p.text):
                            tested += 1
                            sentence_p = p.model_copy(update={"text": sentence})
                            try:
                                research_terms.compile_paragraph(
                                    sentence_p,
                                    task.question,
                                    task.cutoff,
                                    old["evidence"],
                                    old.get("calculations", {}),
                                    None,
                                )
                                baseline_valid += 1
                            except (ValueError, core.CaseError):
                                pass
                            mode = (
                                "conditional"
                                if re.match(
                                    r"^(?:If |Assuming |Provided )",
                                    sentence,
                                    re.IGNORECASE,
                                )
                                else "interpretation"
                            )
                            try:
                                compile_claim(
                                    Claim(
                                        mode=mode, text=sentence, citations=p.citations
                                    ),
                                    task,
                                    old["evidence"],
                                    old.get("calculations", {}),
                                )
                                survived += 1
                            except (ValueError, core.CaseError):
                                pass
                row = {
                    "id": ident,
                    "has_answer": has_answer,
                    "has_outlook": has_outlook,
                    "draft_answer_lost": bool(drafted and not has_answer),
                    "lost_with_evidence": bool(tested),
                    "sentences_tested": tested,
                    "legacy_literal_pass": baseline_valid,
                    "candidate_literal_pass": survived,
                    "late_retrieved": len(tail),
                    "late_legacy": len(tail & original),
                    "late_candidate": len(tail & picked),
                    "late_candidate_matched_limits": len(
                        tail & {p.edition for p in matched.values()}
                    ),
                    "context": len(chosen),
                    "primary_queries": len(queries),
                }
                rows.append(row)
                counts.update({k: int(v) for k, v in row.items() if k != "id"})
    if len(rows) != 400 or {r["id"] for r in rows} != set(by_id):
        raise ValueError("Incomplete replay")
    return {
        "submission_sha256": SUBMISSION,
        "questions": len(rows),
        "totals": dict(counts),
        "lost_with_at_least_one_candidate_sentence": sum(
            r["candidate_literal_pass"] > 0 for r in rows
        ),
        "questions_with_new_late_editions": sum(r["late_retrieved"] > 0 for r in rows),
        "questions_with_late_edition_in_old_context": sum(
            r["late_legacy"] > 0 for r in rows
        ),
        "questions_with_late_edition_in_candidate_context": sum(
            r["late_candidate"] > 0 for r in rows
        ),
        "rows": sorted(rows, key=lambda r: r["id"]),
    }
