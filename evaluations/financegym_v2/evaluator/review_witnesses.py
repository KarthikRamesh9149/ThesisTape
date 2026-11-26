"""Audit the review quotation against the actual text each paid reviewer saw."""

import json
import subprocess
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

SNAPSHOT = "416ce50f0df3f5916603d1fb940c6923bac559e7"
REVISIONS = {
    "paired": "9482eec491cb0f42765d5f6a738d2f8fc54978b4",
    "transfer-pilot": "478c90b2278b642d4c76e22d227c1f9d1223dad3",
    "web-pilot": "5bf224fb74549a519698faa64f03b79e92eb1723",
    "unseeded-pilot": "34c1b8df66a3f745bddb85e14d11688ad452adda",
    "web-0e7bc6e54e1a8be44a392c1db5d10bd9b198eeb8d19e084b82a242553e684c23-pilot": "a35280e02955a25d04141a5e0de5cd3f81fcbbe4",
    "gm-confirmation-pilot": "520cc604d02d4d965a134a1120e677010bfb452f",
    "final-web-holdout-pilot": "8e32a6a2fb528faa0ef9a24b41a0e2a3b3a08969",
    "signed-second-confirmation-pilot": "f5980f1d131b936ae7c4221799d0bdda26dbbaaf",
    "paired-transfer-pilot": "bbf88fe65a3c9d64af9716eaa794262bf8f53dcc",
}


def capture(folder, record, corpus):
    # Runs in an isolated interpreter at the original generation revision.
    from evaluations.financegym_v2 import checkpoint
    from evaluations.financegym_v2 import workflow as w

    original = checkpoint.terminal_result(folder, record)
    attempts = []
    assemble, request = w.assemble, w.request
    basic_material = {}
    history = original.get("history", [])
    usable = [
        stage.removesuffix(".format")
        for event, stage in record["events"]
        if event == "reserve"
        and stage.startswith(("review.initial", "review.recheck"))
        and record["calls"][stage].get("output")
    ]

    class PrefixVerified(Exception):
        """A later failure has no final memo. Stop after its last paid review."""

    def collect(task, needs, draft, evidence, calculations):
        memo, blocks, issues = assemble(task, needs, draft, evidence, calculations)
        lines, order, items = memo.splitlines(), -1, {}
        for key in (*needs, *w.FIELDS):
            for c in blocks.get(key, []):
                prefix = f"**{w.FORECAST_LABELS[key]}.** " if key in w.FIELDS else ""
                links = " ".join(
                    f"[{pid}, {evidence[pid].locator}](<{evidence[pid].url}>)"
                    for pid in c["pids"]
                )
                rendered = prefix + c["text"] + " " + links
                order = lines.index(rendered, order + 1)
                if c.get("line_number", order) != order:
                    raise ValueError(
                        "Compiler and original memo disagree on the claim location"
                    )
                items.setdefault(key, []).append(
                    {
                        "text": c["text"],
                        "rendered": rendered,
                        "line_number": order,
                        "pids": c["pids"],
                    }
                )
        attempts.append({"memo": memo, "items": items})
        basic_material.update(blocks=blocks, issues=issues, needs=needs)
        return memo, blocks, issues

    def observe(stage, model, instructions, payload, schema, limit, ask):
        result = request(stage, model, instructions, payload, schema, limit, ask)
        if stage == "lead.revise":
            attempts[-1]["original_writer_feedback"] = payload["repair"]
        if stage in {"review.initial", "review.recheck"}:
            a = attempts[-1]
            if a["memo"] != payload["exact_memo"] or payload["item_text"] != {
                k: [c["text"] for c in values] for k, values in a["items"].items()
            }:
                raise ValueError("Independent review received a different item or memo")
            receipt = record["calls"].get(stage + ".format", record["calls"][stage])
            if result.model_dump() != json.loads(receipt["output"]):
                raise ValueError("Review differs from its sealed provider output")
            a.update(
                stage=stage,
                review=result.model_dump(),
                receipt=receipt["receipt_sha256"],
                needs=list(payload["needs"]),
                calculations=payload["calculations"],
                request=receipt["request_sha256"],
                issues=deepcopy(basic_material["issues"]),
            )
            if not history:
                a["original_failures"] = w.assess(
                    a["memo"], **deepcopy(basic_material), review=result
                )
                if stage == usable[-1]:
                    raise PrefixVerified
        return result

    with patch.object(w, "assemble", collect), patch.object(w, "request", observe):
        if history:
            checkpoint.replay(record, corpus, original)
        else:
            if original["state"] != "failed" or not usable:
                raise ValueError("Expected a failed assignment with an earlier review")
            try:
                checkpoint.replay(record, corpus, None)
            except PrefixVerified:
                pass
            else:
                raise ValueError("Could not verify the original paid review prefix")
    if [a["stage"] for a in attempts] != list(dict.fromkeys(usable)):
        raise ValueError("Replay missed a paid review")
    if history:
        for a, h in zip(attempts, history, strict=True):
            if (
                w.digest(a["memo"].encode()) != h["reviewed_sha256"]
                or a["review"] != h["review"]
            ):
                raise ValueError("The paid review or its original draft changed")
            a["original_failures"] = h["failures"]
    return attempts


def audit():
    from evaluations.financegym_v2 import test_spend
    from evaluations.financegym_v2 import workflow as w
    from evaluations.financegym_v2.evaluator.forecast_handoff_replay import (
        frozen_capture,
    )
    from scripts.run_checkpoint import load

    frozen = subprocess.check_output(
        [
            "git",
            "show",
            SNAPSHOT + ":evaluations/financegym_v2/research/test-charges.json",
        ],
        cwd=test_spend.RUNS.parents[1],
    )
    with TemporaryDirectory() as tmp:
        ledger = Path(tmp) / "charges.json"
        ledger.write_bytes(frozen)
        archive = test_spend._archived(ledger)
    totals, rows, assignments = Counter(), [], 0
    for key, charge in sorted(archive.items(), key=lambda pair: pair[1]["path"]):
        path = charge["path"]
        folder = test_spend.RUNS / path
        if test_spend._charge(folder, test_spend.RUNS) != (key, charge):
            raise ValueError("Missing or changed paid assignment")
        record = load(folder / "run.json")
        if not any(
            k.startswith(("review.initial", "review.recheck")) and v.get("output")
            for k, v in record["calls"].items()
        ):
            continue
        revision = REVISIONS[folder.parents[1].name]
        attempts = frozen_capture(folder, test_spend.RUNS, revision, "witnesses")
        assignments += 1
        for attempt in attempts:
            lines, items = attempt["memo"].splitlines(), attempt["items"]
            counts, exceptions = Counter(), []
            review = w.Review.model_validate(attempt["review"])
            findings = w.assess(
                attempt["memo"],
                items,
                attempt["issues"],
                attempt["needs"],
                review,
                attempt["calculations"],
            )
            empty = w.review_text_fields(attempt["needs"], items).get(
                "unanswered_items", []
            )
            for verdict in review.checks:
                key, witness = verdict.item, verdict.witness
                counts["verdicts"] += 1
                if verdict.grade != "direct":
                    continue
                counts["direct"] += 1
                originally_failed = verdict.reason in attempt["original_failures"].get(
                    key, []
                )
                located = w.witnessed(witness, items.get(key, []), lines)
                counts["original_witness_rejections"] += originally_failed
                counts["current_witness_rejections"] += not located
                if originally_failed or not located:
                    exception = {
                        "item": key,
                        "witness_sha256": w.digest(witness.encode()),
                        "original_rejected": originally_failed,
                        "currently_located": located,
                        "located_in_other_items": [
                            k
                            for k, blocks in items.items()
                            if k != key and w.witnessed(witness, blocks, lines)
                        ],
                    }
                    if not located:
                        hint = w.quotation_issue(
                            verdict,
                            items,
                            attempt["issues"],
                            review,
                            lines,
                            attempt["calculations"],
                        )
                        if (
                            hint not in findings.get(key, [])
                            or verdict.reason in findings[key]
                        ):
                            raise ValueError(
                                "Unlocated review quotation was accepted or misassigned"
                            )
                        counts["on_initial_review"] += (
                            attempt["stage"] == "review.initial"
                        )
                        writer_feedback = attempt.get("original_writer_feedback")
                        if writer_feedback is not None:
                            forwarded = verdict.reason in writer_feedback.get(key, [])
                            counts["old_reasons_confirmed_in_writer_request"] += (
                                forwarded
                            )
                            exception["original_reason_passed_to_writer"] = forwarded
                        counts["empty_items_marked_direct"] += key in empty
                        counts["found_related_item"] += (
                            "Related wording appears" in hint
                        )
                        counts["found_checked_calculation"] += (
                            "from checked calculation" in hint
                        )
                        counts["with_source_passage_leads"] += "(P" in hint
                        exception.update(repair_feedback=hint, item_empty=key in empty)
                    exceptions.append(exception)
            totals.update(counts)
            rows.append(
                {
                    "assignment": path,
                    "stage": attempt["stage"],
                    "original_revision": revision,
                    "memo_sha256": w.digest(attempt["memo"].encode()),
                    "review_receipt_sha256": attempt["receipt"],
                    "review_request_sha256": attempt["request"],
                    "assignment_state": record["state"],
                    "counts": dict(counts),
                    "exceptions": exceptions,
                }
            )
    return {
        "ledger_revision": SNAPSHOT,
        "ledger_sha256": w.digest(frozen),
        "scope": "Replays the exact texts and receipts for every completed primary independent review in the sealed campaign, including reviewed drafts from later-failed assignments. New feedback is computed on the original inputs. No draft is regenerated or regraded.",
        "sealed_assignments": len(archive),
        "assignments_with_reviewed_text": assignments,
        "reviews": len(rows),
        "counts": dict(totals),
        "by_review": rows,
        "additional_model_calls": 0,
        "official_score": False,
    }


if __name__ == "__main__":
    from evaluations.financegym_v2.__main__ import offline
    from scripts.sol_baseline import json_bytes

    offline()
    print(json_bytes(audit()).decode(), end="")
