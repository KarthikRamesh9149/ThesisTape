"""Full offline engineering rehearsal. No model outputs are generated or submitted."""

import argparse
import json
import statistics
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from evaluations.financegym import runner
from scripts.research_desk_agent import Search
from scripts.run_checkpoint import load, publish
from scripts.sol_baseline import json_bytes

from .. import batch, coverage, history, research_policy, workflow
from ..__main__ import offline
from ..evidence import archived_passages, digest
from .task_inventory import inventory


def require(condition, label):
    if not condition:
        raise ValueError(label)


def archive():
    manifest = load(history.RESULTS / "manifest.json")
    for filename, expected in sorted(manifest["shards"].items()):
        path = history.RESULTS / filename
        require(digest(path.read_bytes()) == expected, "Archive hash")
        with ZipFile(path) as z:
            groups = defaultdict(list)
            for member in z.namelist():
                ident, stage, name = member.split("/", 2)
                if stage == "primary":
                    groups[ident].append((name, member))
            for ident, members in sorted(groups.items()):
                run = json.loads(z.read(ident + "/primary/run.json"))
                queries, pool = [], []
                for name, member in sorted(members):
                    if name.startswith("searches/"):
                        record = json.loads(z.read(member))["body"]
                        queries.append(record["request"]["query"])
                        pool.extend(archived_passages(record, run["cutoff"]))
                yield ident, run["question"], run["cutoff"], queries, pool


def exercise(task, queries, pool, *, lookup=None, inspect_writer=None):
    """Inject only original question spans and transport records. Deliberately fail the writer."""
    stages = []
    received = []
    sent = []

    def search(jobs, cutoff):
        require(cutoff == task.cutoff, "Unbound retrieval")
        sent.extend(j.query for j in jobs)
        if lookup is not None:
            fresh = lookup(jobs, cutoff)
            pool.extend(fresh)
            return fresh
        return pool

    def fixture(stage, prompt, limit, **kwargs):
        stages.append(stage)
        data = json.loads(prompt["input"])
        require(
            data["question"] == task.question and data["cutoff"] == task.cutoff,
            "Task drift",
        )
        if stage == "orchestrator.plan":
            spans = coverage.clauses(task.question) or [task.question]
            needs = [
                workflow.Need(
                    anchor=a[:400],
                    question=("Address " + a)[:340],
                    search=Search(
                        query=(
                            queries[i]
                            if i < len(queries) and len(queries[i]) >= 5
                            else task.question
                        )[:240],
                        titles=[],
                        filing_terms="",
                    ),
                )
                for i, a in enumerate(spans)
            ]
            return workflow.Plan(
                needs=needs, requires_calculation=False
            ).model_dump_json()
        if stage == "research.evidence":
            return '{"searches":[],"open_pages":[]}'
        if stage == "research.supplement":
            # Exercise the optional reader without choosing evidence for a model.
            schema = prompt["text"]["format"]["schema"]
            options = schema["properties"]["selections"]["items"]["enum"]
            require(
                options
                and set(options) == set(data["passages"])
                and len(options) == len(data["passages"])
                and all(key.startswith("E") for key in options),
                "Supplement options differ from the dated packet",
            )
            for row in data["passages"].values():
                source = data["source_documents"][row["doc"]] if "doc" in row else row
                require(
                    source["available"] <= task.cutoff
                    and any(
                        p.edition == source["edition"]
                        and p.available == source["available"]
                        and p.text == row["text"]
                        for p in pool
                    ),
                    "Supplement passage differs from the dated source",
                )
            return workflow.AdditionalEvidence(selections=[]).model_dump_json()
        if stage == "research.arithmetic":
            # A deterministic comparison trigger can override the empty planner fixture.
            # No reference operands, answers or computations are injected.
            return '{"operations":[]}'
        if stage == "forecast.analyze":
            return '{"hypotheses":[]}'
        if stage == "lead.memo":
            for passage in data["passages"].values():
                if "doc" in passage:
                    passage = {**data["source_documents"][passage["doc"]], **passage}
                received.append(passage)
            require(all(p["available"] <= task.cutoff for p in received), "Date leak")
            if inspect_writer:
                inspect_writer(received)
            return '{"answers":[],"outlook":null}'
        if stage == "review.initial":
            return '{"checks":[],"missed_question_parts":[],"unsupported_claims":[]}'
        raise AssertionError(stage)

    report = workflow.research(
        task, search, fixture, arm="adaptive", allow_repair=False
    )
    require(report["state"] == "withheld", "Empty answer released")
    return {
        "stages": stages,
        "queries": len(sent),
        "pool": len(pool),
        "writer_passages": len(received),
        "distinct_editions": len({p["edition"] for p in received}),
        "source_kinds": sorted({p["kind"] for p in received}),
        "packet_sha256": digest(json_bytes(received)),
        "decision_sha256": digest(json_bytes(report)),
    }


def scheduler(plan, folder):
    """Exercise the real allocation and start journal with reserved fake spend and forced restarts."""
    path = folder / "checkpoint.json"
    rows = plan["assignments"]
    restarted = 0
    applied = {}
    spent = Decimal(0)
    for i, row in enumerate(rows):
        if i and i % 37 == 0:
            restored = load(path)
            batch._validate_journal(restored, rows, True)
            require(
                sorted(restored) == sorted(r["case"] for r in rows[:i]),
                "Lost prefix",
            )
            applied = restored
            restarted += 1
        ticket = batch.allocated_ticket(plan, row, len(rows) - i - 1, spent)
        require(row["case"] not in applied, "Duplicate assignment")
        applied[row["case"]] = digest(json_bytes(ticket))
        spent += Decimal(ticket["cap_usd"])
        require(
            spent + Decimal(ticket["unstarted_reserve_usd"])
            <= Decimal(plan["maximum_usd"]),
            "Overcommit",
        )
        publish(path, json_bytes(applied))
    require(spent == Decimal(plan["maximum_usd"]), "Pool mismatch")
    require(len(load(path)) == 400, "Missing journal entry")
    return {
        "forced_prefix_reloads": restarted,
        "simulated_maximum_usd": str(spent),
        "slots": len(applied),
        "journal_sha256": digest(path.read_bytes()),
    }


def rehearsal(path, folder, *, sec_cache=None):
    offline()
    questions = runner.tasks(path)
    folder.mkdir(parents=True, exist_ok=True)
    original = history.RESULTS / "answers.jsonl"
    require(
        digest(original.read_bytes()) == history.SUBMISSION, "Original answers changed"
    )
    runner.validate_file(path, original)
    reports = list(map(json.loads, original.read_bytes().splitlines()))
    plans = {
        arm: batch.prepare(
            path,
            arm,
            Decimal(".32"),
            pool_usd=Decimal(78),
            unstarted_floor_usd=Decimal(".18"),
            recover_withheld=True,
        )
        for arm in workflow.ARMS
    }
    check = {q["task_id"]: (q["question"], q["cutoff"]) for q in questions}
    indexed = {}
    for arm, plan in plans.items():
        require(len(plan["assignments"]) == 400, "Missing assignment")
        for ticket, row in zip(plan["assignments"], questions, strict=True):
            task = workflow.Task(row["question"], row["cutoff"])
            first = workflow.first_request(task, arm)
            require(
                json.loads(first["input"]) == task.public()
                and ticket["case"] == row["task_id"]
                and ticket["first_request_sha256"] == digest(json_bytes(first)),
                "First request mismatch",
            )
    recovered = {}
    for ident, q, cutoff, queries, pool in archive():
        require(
            ident not in indexed and check[ident] == (q, cutoff), "Original mismatch"
        )
        task = workflow.Task(q, cutoff)
        original = indexed[ident] = exercise(task, queries, pool)
        if sec_cache is not None and not pool:
            from .sec_handoff import recover

            trial, proof = recover(task, sec_cache)
            recovered[ident] = {"original": original, "recovery": trial, **proof}
            if trial["writer_passages"]:
                indexed[ident] = trial
    require(set(check) == set(indexed), "Missing original attempts")
    with TemporaryDirectory() as tmp:
        temp = Path(tmp)
        schedule = scheduler(plans["adaptive"], temp)
        # Test the candidate exporter on deliberately labelled transport fixtures containing real links.
        fixture = temp / "engineering-only.jsonl"
        encoded = []
        for row, original_row in zip(questions, reports, strict=True):
            text = original_row["report"]
            require(
                (row["question"], row["cutoff"])
                == (original_row["question"], original_row["cutoff"]),
                "Order changed",
            )
            if len(text) > research_policy.READER_LIMIT:
                text = next(
                    line
                    for line in text.splitlines()
                    if "](" in line and len(line) < 11900
                )
                text = "ENGINEERING FIXTURE ONLY\n" + text
            encoded.append(
                json.dumps({**original_row, "report": text}, ensure_ascii=False)
            )
        fixture.write_text("\n".join(encoded) + "\n")
        verified = batch.validate_file(path, fixture)
        rejected = []
        for reason, lines in [
            ("missing", encoded[:-1]),
            ("duplicate", encoded[:-1] + [encoded[0]]),
            ("reordered", encoded[::-1]),
            ("partial", encoded[:-1] + [encoded[-1][:-1]]),
        ]:
            fixture.write_text("\n".join(lines) + "\n")
            try:
                batch.validate_file(path, fixture)
            except ValueError:
                rejected.append(reason)
        require(len(rejected) == 4, "Invalid export accepted")
    # Only now join independently annotated categories and original section indicators.
    cases = inventory(path)
    entries = []
    for q, r in zip(cases, reports, strict=True):
        record = indexed[q["task_id"]]
        memo = r["report"]
        entries.append(
            {
                "order": q["order"],
                "id": q["task_id"],
                **record,
                "answer": "\n## Answer\n" in memo,
                "outlook": "\n## Outlook\n" in memo,
                "length": len(memo),
                "outlook_position": memo.find("\n## Outlook\n"),
            }
        )

    def group(items):
        return {
            "n": len(items),
            "without_answer": sum(not x["answer"] for x in items),
            "without_outlook": sum(not x["outlook"] for x in items),
            "only_wiki_in_fixture": sum(
                x["source_kinds"] == ["wikimedia_revision"] for x in items
            ),
            "forecast_routed": sum("forecast.analyze" in x["stages"] for x in items),
            "median_fixture_editions": statistics.median(
                x["distinct_editions"] for x in items
            ),
        }

    by_topic = {
        k: group([e for e, q in zip(entries, cases, strict=True) if k in q["domains"]])
        for k in sorted({k for q in cases for k in q["domains"]})
    }
    raw = b"".join((json.dumps(e, sort_keys=True) + "\n").encode() for e in entries)
    publish(folder / "replay.jsonl", raw)
    result = {
        "registrations": {k: plan["registration"] for k, plan in plans.items()},
        "workflow_sha256": plans["adaptive"]["workflow_sha256"],
        "original_sha256": history.SUBMISSION,
        "replay_sha256": digest(raw),
        "original_rows": len(reports),
        "provider_calls": 0,
        "model_generated_reports": 0,
        "real_400_candidate_scores": 0,
        "scope": "V1 archives with fixture plans and deliberately empty candidate answers. No recommendation or score.",
        "fixture_export": verified,
        "negative_exports_rejected": rejected,
        "scheduler": schedule,
        "rows_over_12000": sum(r["length"] > 12000 for r in entries),
        "outlooks_after_window": sum(r["outlook_position"] >= 12000 for r in entries),
        "reached_writer": sum("lead.memo" in e["stages"] for e in entries),
        "stage_counts": dict(Counter(k for e in entries for k in e["stages"])),
        "overall": group(entries),
        "by_question_signal": by_topic,
    }
    if sec_cache is not None:
        result["scope"] = (
            "V1 archived pools plus separate original SEC transport replay for empty pools. "
            "Scripted plans and empty drafts. No fresh generation or report quality scores."
        )
        result["initial_handoffs"] = result["reached_writer"] - sum(
            bool(r["recovery"]["writer_passages"]) for r in recovered.values()
        )
        result["empty_pool_retries"] = recovered
    publish(folder / "rehearsal.json", json_bytes(result))
    print(json.dumps(result["overall"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("questions", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "--sec-cache",
        type=Path,
        help="Replay saved SEC responses for empty archives, without any network access",
    )
    args = parser.parse_args()
    rehearsal(args.questions, args.folder, sec_cache=args.sec_cache)
