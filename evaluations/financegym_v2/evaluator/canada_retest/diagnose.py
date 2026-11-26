"""Reconstruct the reviewer's actual input and decision from the Canada provider receipts."""

import io
import json
import subprocess
import sys
import tarfile
import tempfile
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from evaluations.financegym_v2 import test_spend, workflow
from evaluations.financegym_v2.__main__ import offline
from evaluations.financegym_v2.evaluator import paired_web_test
from evaluations.financegym_v2.evaluator.canada_retest import run
from evaluations.financegym_v2.evidence import digest
from evaluations.financegym_v2.web_session import PendingSearch
from scripts.sol_baseline import json_bytes
from scripts.sol_provider import reservation_cost
from scripts.team_meter import funded_limit, recorded_output

REVISION = "09f3bf89312c446f6498da7c5616724ecc33faaf"


class EndOfReceipts(Exception):
    pass


def capture(questions, folder, witness):
    offline()
    plan = run.prepare(questions)
    _, rows = paired_web_test.inspect(folder, plan, witness)
    ((ticket, session, meter, result),) = rows
    if result is None:
        raise ValueError("A terminal assignment is required")
    record = meter.record
    reserve_order = iter(s for event, s in record["events"] if event == "reserve")
    reviews = []
    writer_inputs = {}
    next_step = None

    def ask(stage, prompt, limit):
        nonlocal next_step
        ctx = json.loads(prompt["input"])
        if stage in ("review.initial", "review.recheck"):
            reviews.append(
                {
                    "stage": stage,
                    "exact_memo": ctx["exact_memo"],
                    "items": ctx["item_text"],
                    "issues": ctx["compiler_issues"],
                }
            )
        if stage == "lead.memo":
            writer_inputs.update(
                needs=ctx["needs"],
                forward=ctx["forward_obligations"],
                passages=ctx["passages"],
                documents=ctx.get("source_documents", {}),
            )
        expected = next(reserve_order, None)
        if expected is None:
            next_step = stage
            raise EndOfReceipts
        if expected != stage:
            raise ValueError(
                "Saved provider stage order differs from the running workflow"
            )
        value = recorded_output(record["calls"][stage], stage, prompt, limit)
        if reviews and reviews[-1]["stage"] == stage:
            reviews[-1]["verdict"] = json.loads(value)
        return value

    inputs = {}
    original_pack = workflow.pack_prompt

    def observe(prompt):
        packed = original_pack(prompt)
        if "exact_memo" in json.loads(prompt["input"]):
            inputs.update(raw=prompt, before=packed)
        return packed

    original_assemble = workflow.assemble

    def assembled(*args):
        memo, blocks, issues = original_assemble(*args)
        inputs["blocks"] = blocks
        return memo, blocks, issues

    try:
        with (
            patch.object(workflow, "pack_prompt", observe),
            patch.object(workflow, "assemble", assembled),
        ):
            computation = workflow.research(
                session.task, session.bind(record), ask, arm=ticket["arm"]
            )
    except (EndOfReceipts, PendingSearch):
        if result["state"] != "failed":
            raise ValueError(
                "Released or withheld decision lacks its source or model receipts"
            ) from None
    else:
        if computation != result:
            raise ValueError("Recomputed research decision changed")
    if next(reserve_order, None) is not None:
        raise ValueError("Saved provider calls were not consumed")
    return {
        "inputs": inputs,
        "state": result["state"],
        "result_sha256": record["result_sha256"],
        "reasons": result.get("reasons", {}),
        "report": workflow.release(result)
        if result["state"] in {"complete", "qualified"}
        else None,
        "calls": {s: r["estimated_model_cost_usd"] for s, r in record["calls"].items()},
        "settled_usd": str(meter.spent),
        "held_usd": record["unreconciled_reservation_usd"],
        "next_unbilled_stage": next_step,
        "reviews": reviews,
        "writer_input": writer_inputs,
    }


def frozen(questions):
    folder = run.RUN / "canada-domestic-demand/team"
    key, charge = test_spend._charge(folder, test_spend.RUNS)
    if test_spend._archived(test_spend.ARCHIVE).get(key) != charge:
        raise ValueError("The Canada checkpoint differs from its sealed charge")
    archive = subprocess.check_output(
        [
            "git",
            "archive",
            REVISION,
            "scripts",
            "evaluations/financegym_v2",
            ":(glob)evaluations/**/*.py",
            "evaluations/paired/protocol.json",
        ],
        cwd=test_spend.RUNS.parents[1],
    )
    child = (
        "import json,runpy,sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
        "m=runpy.run_path(sys.argv[2]); print(json.dumps(m['capture'](*map(Path,sys.argv[3:]))))"
    )
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:
            files.extractall(tmp, filter="data")
        return json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-IB",
                    "-c",
                    child,
                    tmp,
                    __file__,
                    str(questions.resolve()),
                    str(run.RUN),
                    str(run.HERE / "admission.json"),
                ],
                cwd=tmp,
            )
        )


def audit(data):
    from evaluations.financegym_v2.prompt_packet import pack_prompt, review_text

    counted = json.loads((run.HERE / "review-counts.json").read_text())
    raw = data["inputs"]["raw"]
    before = data["inputs"]["before"]
    after = pack_prompt(raw)
    original = json.loads(raw["input"])
    packed = json.loads(after["input"])
    if (
        review_text(packed) != original["exact_memo"]
        or packed["item_text"] != original["item_text"]
    ):
        raise ValueError("The reviewer lost memo wording")
    if {k: v["text"] for k, v in packed["passages"].items()} != {
        k: v["text"] for k, v in original["passages"].items()
    }:
        raise ValueError("The reviewer lost evidence")
    for pid, row in packed["passages"].items():
        restored = {**packed["source_documents"][row["doc"]], **row}
        restored.pop("doc")
        if "url_suffix" in restored:
            restored["url"] = restored["edition"] + restored.pop("url_suffix")
        if (
            restored != original["passages"][pid]
            or restored["available"] > original["cutoff"]
        ):
            raise ValueError("Dated source or URL changed")
    remaining = run.CAP - Decimal(data["settled_usd"])
    checks = {}
    for name, prompt in [("before", before), ("after", after)]:
        saved = counted[name]
        if digest(json_bytes(prompt)) != saved["request_sha256"]:
            raise ValueError("Token count belongs to another request")
        count = saved["input_tokens"]
        granted = funded_limit(
            "review.initial", prompt["model"], count, remaining, 2700
        )
        reservation = reservation_cost(count, granted, prompt["model"])
        checks[name] = {
            **saved,
            "limit_returned_by_meter": granted,
            "required_reservation_usd": str(reservation),
            "would_fit": reservation <= remaining,
        }
    return {
        "paid_revision": REVISION,
        "cutoff": original["cutoff"],
        "state": data["state"],
        "reasons": data["reasons"],
        "calls": data["calls"],
        "settled_usd": data["settled_usd"],
        "held_usd": data["held_usd"],
        "remaining_assignment_usd": str(remaining),
        "released_direct_items": 0,
        "possible_direct_items": 6,
        "stage_before_which_paid_run_stopped": data["next_unbilled_stage"],
        "restored_memo_sha256": digest(original["exact_memo"].encode()),
        "matched_sentences": sum(map(len, original["item_text"].values())),
        "matched_source_passages": len(original["passages"]),
        "source_editions": len(packed["source_documents"]),
        "review_reservation": checks,
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("questions", type=Path)
    args = parser.parse_args()
    offline()
    print(json.dumps(audit(frozen(args.questions)), indent=2))
