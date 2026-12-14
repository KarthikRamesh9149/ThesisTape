"""Operator-only transfer review. Replay frozen, paid requests and assess unchanged historical memos."""

import argparse
import copy
import io
import json
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch

ENGINE = "478c90b2278b642d4c76e22d227c1f9d1223dad3"
LEDGER = "20ed9c098e403c93891a426d1e8b15d2498924b5"
REPO = Path(__file__).resolve().parents[3]
ROOT = REPO / "runs/financegym-v2"
DEFAULT_OUTPUT = ROOT / "nov26/transfer-review-replay"


def _capture_case(folder, ticket, corpus, audited):
    # This function executes in an isolated interpreter using the frozen Git tree.
    from evaluations.financegym_v2 import calculations, checkpoint, test_spend
    from evaluations.financegym_v2 import workflow as w
    from scripts.research_team import check_configuration

    record = checkpoint.saved_record(folder, ticket)
    if record is None:
        historical = next(
            (
                r
                for r in audited.values()
                if r["path"] == folder.relative_to(folder.parents[3]).as_posix()
            ),
            None,
        )
        return {
            "original_state": historical["state"] if historical else "missing",
            "settled_usd": historical["settled"] if historical else None,
            "verification": "missing_checkpoint",
            "attempts": [],
        }
    key, charge = test_spend._charge(folder, folder.parents[3])
    if charge != audited.get(key):
        raise ValueError(
            "Paid checkpoint differs from the independently archived charge record"
        )
    check_configuration(record, checkpoint.configuration(ticket, corpus))
    if record["state"] not in checkpoint.TERMINAL:
        raise ValueError("A paid checkpoint is unfinished")
    result = checkpoint.terminal_result(folder, record)
    output = {
        "original_state": result["state"],
        "verification": "paid_checkpoint",
        "settled_usd": charge["settled"],
        "checkpoint_sha256": charge["evidence_sha256"],
        "source_corpus_sha256": record["corpus_sha256"],
        "attempts": [],
    }
    if result["state"] == "failed" or not result.get("history"):
        return output

    assemble, assess, request, compile_plan = (
        w.assemble,
        w.assess,
        w.request,
        calculations.compile_plan,
    )
    attempts, operations = [], []

    def capture_math(ops, passages, rule):
        operations[:] = [o.model_dump() for o in ops]
        return compile_plan(ops, passages, rule)

    def capture_draft(task, needs, draft, evidence, calcs):
        memo, blocks, issues = assemble(task, needs, draft, evidence, calcs)
        attempts.append(
            {
                "memo": memo,
                "task": task.public(),
                "needs": {k: n.model_dump() for k, n in needs.items()},
                "draft": draft.model_dump(),
                "passages": {k: p.public() for k, p in evidence.items()},
                "operations": copy.deepcopy(operations),
                "calculation_sha256": w.digest(w.json_bytes(calcs)),
            }
        )
        return memo, blocks, issues

    def capture_review(stage, model, instructions, payload, schema, limit, ask):
        value = request(stage, model, instructions, payload, schema, limit, ask)
        if stage in {"review.initial", "review.recheck"}:
            current = attempts[-1]
            if (
                payload["exact_memo"] != current["memo"]
                or payload["passages"] != current["passages"]
                or payload["needs"] != current["needs"]
            ):
                raise ValueError(
                    "Independent review request differs from the compiled material"
                )
            receipt_stage = (
                stage + ".format" if stage + ".format" in record["calls"] else stage
            )
            call = record["calls"][receipt_stage]
            if w.Review.model_validate_json(call["output"]) != value:
                raise ValueError(
                    "Independent review output does not match its paid receipt"
                )
            dispatches = [
                name for event, name in record["events"] if event == "reserve"
            ]
            writers = [
                name
                for name in dispatches[: dispatches.index(stage)]
                if name.startswith(("lead.memo", "lead.revise"))
            ]
            current["writer_receipts"] = {
                name: record["calls"][name]["receipt_sha256"] for name in writers
            }
            current.update(
                stage=stage,
                review=value.model_dump(),
                reviewer_request_sha256=record["calls"][stage]["request_sha256"],
                reviewer_output_receipt_sha256=call["receipt_sha256"],
            )
        return value

    def capture_assessment(*args):
        failures = assess(*args)
        attempts[-1]["original_basic_findings"] = copy.deepcopy(failures)
        return failures

    with (
        patch.object(w, "assemble", side_effect=capture_draft),
        patch.object(w, "assess", side_effect=capture_assessment),
        patch.object(w, "request", side_effect=capture_review),
        patch.object(calculations, "compile_plan", side_effect=capture_math),
    ):
        checkpoint.replay(record, corpus, result)
    if len(attempts) != len(result["history"]):
        raise ValueError("Review history does not cover all replayed drafts")
    for attempt, item in zip(attempts, result["history"], strict=True):
        inputs_digest = w.digest(
            w.json_bytes([attempt["task"], attempt["needs"], attempt["passages"]])
        )
        if (
            w.digest(attempt["memo"].encode()) != item["reviewed_sha256"]
            or attempt["review"] != item["review"]
            or inputs_digest != item["inputs_sha256"]
        ):
            raise ValueError(
                "Original review, exact memo or dated inputs do not match their hashes"
            )
        before = attempt.pop("original_basic_findings")
        carried = {
            k: list((Counter(v) - Counter(before.get(k, []))).elements())
            for k, v in item["failures"].items()
        }
        attempt["carried_findings"] = {k: v for k, v in carried.items() if v}
        attempt["inputs_sha256"] = inputs_digest
        attempt["original_memo_sha256"] = item["reviewed_sha256"]
    if attempts[-1]["memo"] != result["memo"]:
        raise ValueError("Terminal memo differs from the final reviewed draft")
    output["attempts"] = attempts
    return output


def _frozen(root, cache, ledger):
    from evaluations.financegym_v2 import test_spend
    from evaluations.financegym_v2.evaluator import transfer_study as study
    from scripts.disney_hulu_case import read_saved_file
    from scripts.sol_baseline import json_bytes

    plan = study.plan()
    tranche = root / "nov26/transfer-pilot"
    if read_saved_file(tranche / "registration.json") != json_bytes(plan):
        raise ValueError(
            "Frozen Git revision does not reproduce the paid transfer registration"
        )
    archived = test_spend._archived(ledger)
    cases = {r["id"]: r for r in study.locked("agent.json")["cases"]}
    result = []
    for ticket in plan["assignments"]:
        cid, arm = ticket["case"], ticket["arm"]
        case = cases[cid]
        corpus = study.corpus(case, cache / "agent")
        row = _capture_case(tranche / cid / arm, ticket, corpus, archived)
        result.append(
            {
                "case": cid,
                "arm": arm,
                "source_pdf_sha256": case["source"]["sha256"],
                **row,
            }
        )
    return {"registration": plan["registration"], "rows": result}


def capture(root):
    """Recreate the paid implementation from Git, independent of subsequent workflow changes."""
    # Only the original engine and its signed experiment inputs go in the isolated import tree.
    raw = subprocess.check_output(
        ["git", "archive", ENGINE, "scripts", "evaluations/financegym_v2"], cwd=REPO
    )
    committed_ledger = subprocess.check_output(
        [
            "git",
            "show",
            LEDGER + ":evaluations/financegym_v2/research/test-charges.json",
        ],
        cwd=REPO,
    )
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        with tarfile.open(fileobj=io.BytesIO(raw)) as tree:
            tree.extractall(work, filter="data")
        ledger = work / "archived-test-charges.json"
        ledger.write_bytes(committed_ledger)
        child = subprocess.run(
            [
                sys.executable,
                "-IB",
                str(Path(__file__).resolve()),
                "_capture",
                str(work),
                str(root.resolve()),
                str((root / "nov26/transfer-cache").resolve()),
                str(ledger),
            ],
            cwd=work,
            check=False,
            capture_output=True,
            text=True,
        )
        if child.returncode:
            raise ValueError(
                "Frozen receipt replay failed: " + child.stderr.strip().splitlines()[-1]
            )
        return json.loads(child.stdout)


def recheck(attempt):
    from evaluations.financegym_v2 import calculations
    from evaluations.financegym_v2 import workflow as w
    from evaluations.financegym_v2.evidence import Passage

    task_info = attempt["task"]
    task = w.Task(
        task_info["question"], task_info["cutoff"], task_info["comparison_rule"]
    )
    raw = attempt["passages"]
    if (
        w.digest(w.json_bytes([task.public(), attempt["needs"], raw]))
        != attempt["inputs_sha256"]
        or w.digest(attempt["memo"].encode()) != attempt["original_memo_sha256"]
    ):
        raise ValueError("Captured memo or evidence changed after frozen replay")
    needs = {k: w.Need.model_validate(v) for k, v in attempt["needs"].items()}
    passages = {k: Passage(**v) for k, v in raw.items()}
    ops = (
        calculations.Plan.model_validate(
            {"operations": attempt["operations"]}
        ).operations
        if attempt["operations"]
        else []
    )
    calcs, math_errors = calculations.compile_plan(ops, raw, task.rule)
    draft = w.Draft.model_validate(attempt["draft"])
    memo, blocks, issues = w.assemble(task, needs, draft, passages, calcs)
    findings = w.assess(
        memo, blocks, issues, needs, w.Review.model_validate(attempt["review"]), calcs
    )
    for key, reasons in attempt["carried_findings"].items():
        findings.setdefault(key, []).extend(reasons)
    if math_errors:
        findings["calculations"] = math_errors
    unchanged = memo.encode() == attempt["memo"].encode()
    decision = (
        "needs_new_review"
        if not unchanged
        else ("withheld" if findings else "eligible_unchanged")
    )
    claim_groups = {a.need: a.claims for a in draft.answers}
    if draft.outlook:
        claim_groups.update({k: [getattr(draft.outlook, k)] for k in w.FIELDS})
    passage_hashes = {k: w.digest(w.json_bytes(v)) for k, v in raw.items()}
    quote_hashes = {
        k: [
            {
                "passage": r.passage,
                "passage_sha256": passage_hashes.get(r.passage),
                "quote_sha256": w.digest(r.quote.encode()),
            }
            for claim in claims
            for r in claim.citations
        ]
        for k, claims in claim_groups.items()
    }
    return {
        "attempt": attempt["stage"],
        "decision": decision,
        "original_memo_sha256": attempt["original_memo_sha256"],
        "recompiled_memo_sha256": w.digest(memo.encode()),
        "inputs_sha256": attempt["inputs_sha256"],
        "reviewer_request_sha256": attempt["reviewer_request_sha256"],
        "reviewer_output_receipt_sha256": attempt["reviewer_output_receipt_sha256"],
        "writer_receipts": attempt["writer_receipts"],
        "cited_quote_hashes": quote_hashes,
        "draft_sha256": w.digest(w.json_bytes(attempt["draft"])),
        "original_calculations_sha256": attempt["calculation_sha256"],
        "current_calculations_sha256": w.digest(w.json_bytes(calcs)),
        "passage_sha256": passage_hashes,
        "findings": findings,
    }


def evaluate(root=ROOT):
    from evaluations.financegym_v2 import pilot
    from evaluations.financegym_v2.evidence import digest
    from scripts.sol_baseline import json_bytes

    verified = capture(root)
    results, audit = {}, []
    for original in verified["rows"]:
        row = {k: v for k, v in original.items() if k != "attempts"}
        checks = [recheck(a) for a in original["attempts"]]
        first = next(
            (i for i, c in enumerate(checks) if c["decision"] == "eligible_unchanged"),
            None,
        )
        row.update(
            attempts=checks,
            eligible_attempt=checks[first]["attempt"] if first is not None else None,
        )
        results[(row["case"], row["arm"])] = (
            original["attempts"][first]["memo"] if first is not None else ""
        )
        audit.append(row)
    return {
        "experiment": "retrospective unchanged-review diagnostic",
        "frozen_engine_commit": ENGINE,
        "charge_snapshot_commit": LEDGER,
        "original_registration": verified["registration"],
        "current_workflow_sha256": pilot.registration(),
        "review_policy_sha256": digest(Path(__file__).read_bytes()),
        "eligible": sum(bool(v) for v in results.values()),
        "enrolled": len(results),
        "rows": audit,
        "audit_basis_sha256": digest(json_bytes(audit)),
    }, results


def packet(directory, root=ROOT):
    from evaluations.financegym_v2.evaluator import transfer_grade
    from scripts.run_checkpoint import publish
    from scripts.sol_baseline import json_bytes

    audit, results = evaluate(root)
    directory.parent.mkdir(parents=True, exist_ok=True)
    if directory.exists():
        raise ValueError("Diagnostic packet already exists")
    with tempfile.TemporaryDirectory(dir=directory.parent) as tmp:
        stage = Path(tmp) / "packet"
        transfer_grade.prepare(stage, results)
        publish(stage / "operator/replay.json", json_bytes(audit))
        stage.rename(directory)
    return audit


def main():
    from evaluations.financegym_v2.__main__ import offline
    from evaluations.financegym_v2.evaluator import transfer_grade
    from scripts.disney_hulu_case import read_saved_file
    from scripts.sol_baseline import json_bytes

    offline()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("audit", "prepare", "score"))
    parser.add_argument("--directory", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--graded-sheet", type=Path)
    opt = parser.parse_args()
    if opt.action == "prepare":
        audit = packet(opt.directory)
    else:
        audit, results = evaluate()
        if opt.action == "score":
            if not opt.graded_sheet:
                parser.error("score requires --graded-sheet")
            if read_saved_file(opt.directory / "operator/replay.json") != json_bytes(
                audit
            ):
                raise ValueError(
                    "Candidate or source material differs from the diagnostic packet"
                )
            scores = transfer_grade.score(
                opt.directory, read_saved_file(opt.graded_sheet), results
            )
            print(json.dumps({"experiment": audit["experiment"], **scores}, indent=2))
            return
    print(
        json.dumps(
            {
                "eligible": audit["eligible"],
                "enrolled": audit["enrolled"],
                "rows": [
                    {
                        k: r[k]
                        for k in ("case", "arm", "original_state", "eligible_attempt")
                    }
                    for r in audit["rows"]
                ],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    if len(sys.argv) == 6 and sys.argv[1] == "_capture":
        sys.path.insert(0, sys.argv[2])
        from evaluations.financegym_v2.__main__ import offline

        offline()
        print(json.dumps(_frozen(*map(Path, sys.argv[3:]))))
    else:
        main()
