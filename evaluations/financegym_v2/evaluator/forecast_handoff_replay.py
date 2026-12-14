"""Replay five graded team reports to measure which specialist notes reached the writer."""

import io
import json
import subprocess
import sys
import tarfile
import tempfile
from unittest.mock import patch

SAMPLES = (
    ("paired/nintendo-2024h1/team", "9482eec491cb0f42765d5f6a738d2f8fc54978b4"),
    ("nov26/transfer-pilot/airline/team", "478c90b2278b642d4c76e22d227c1f9d1223dad3"),
    ("nov26/transfer-pilot/cpi/team", "478c90b2278b642d4c76e22d227c1f9d1223dad3"),
    (
        "nov26/web-0e7bc6e54e1a8be44a392c1db5d10bd9b198eeb8d19e084b82a242553e684c23-pilot/bea-advance-2023q3/team",
        "a35280e02955a25d04141a5e0de5cd3f81fcbbe4",
    ),
    (
        "nov26/final-web-holdout-pilot/event-0d14640891fe/team",
        "8e32a6a2fb528faa0ef9a24b41a0e2a3b3a08969",
    ),
)


def capture(folder, root, view):
    """Executed in the historical interpreter, with network access blocked."""
    from evaluations.financegym_v2 import checkpoint, workflow
    from evaluations.financegym_v2.__main__ import offline
    from evaluations.financegym_v2.evidence import local_passages
    from evaluations.financegym_v2.web_session import WebSession
    from scripts.run_checkpoint import load

    offline()
    record = load(folder / "run.json")
    ticket = record["ticket"]
    if ticket.get("source_mode") == "public-web":
        task = workflow.Task(ticket["question"], ticket["cutoff"])
        corpus = WebSession(task, folder.parent / ("web-" + ticket["arm"]))
    elif "transfer-pilot" in folder.parts:
        from evaluations.financegym_v2.evaluator import transfer_study

        cases = transfer_study.locked("agent.json")["cases"]
        (case,) = (c for c in cases if c["id"] == ticket["case"])
        corpus = transfer_study.corpus(case, root / "nov26/transfer-cache/agent")
    else:
        corpus = local_passages(ticket["cutoff"], root / "editions")
    if view == "witnesses":
        # This instrument runs against the original checkout, including versions
        # predating the evaluator. Import only the historical runtime in the child.
        import runpy
        from pathlib import Path

        instrument = runpy.run_path(
            str(Path(__file__).with_name("review_witnesses.py"))
        )
        return instrument["capture"](folder, record, corpus)
    if view == "drafts":
        from evaluations.financegym_v2 import test_spend
        from evaluations.financegym_v2.evaluator.review_replay import _capture_case

        ledger = (
            root.parents[1] / "evaluations/financegym_v2/research/test-charges.json"
        )
        return _capture_case(folder, ticket, corpus, test_spend._archived(ledger))
    request = workflow.request
    material = {}

    def observed(stage, model, instructions, payload, schema, limit, ask):
        value = request(stage, model, instructions, payload, schema, limit, ask)
        if stage == "forecast.analyze":
            material.update(context=payload, notes=value.model_dump())
        elif stage == "lead.memo":
            material["original_writer_scopes"] = [
                item["need"] for item in payload["forecast_notes_to_verify"]
            ]
        return value

    with patch.object(workflow, "request", observed):
        checkpoint.replay(record, corpus, checkpoint.terminal_result(folder, record))
    return material


def frozen_capture(folder, root, revision, view):
    from evaluations.financegym_v2.evidence import ROOT

    if view not in {"drafts", "forecast", "witnesses"}:
        raise ValueError("Unknown historical trace")
    child = (
        "import json,runpy,sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
        "module=runpy.run_path(sys.argv[2]); "
        "print(json.dumps(module['capture'](Path(sys.argv[3]),Path(sys.argv[4]),sys.argv[5])))"
    )
    archive = subprocess.check_output(
        ["git", "archive", revision, "scripts", "evaluations/financegym_v2"],
        cwd=ROOT.parents[1],
    )
    with tempfile.TemporaryDirectory() as tree:
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:
            files.extractall(tree, filter="data")
        return json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-IB",
                    "-c",
                    child,
                    tree,
                    __file__,
                    str(folder),
                    str(root),
                    view,
                ],
                cwd=tree,
            )
        )


def replay():
    from evaluations.financegym_v2 import test_spend, workflow

    archived = test_spend._archived(test_spend.ARCHIVE)
    root = test_spend.RUNS
    rows = []
    for path, revision in SAMPLES:
        folder = root / path
        key, charge = test_spend._charge(folder, root)
        if archived.get(key) != charge:
            raise ValueError("Original checkpoint differs from the sealed charge")
        material = frozen_capture(folder, root, revision, "forecast")
        ctx = material["context"]
        task = workflow.Task(ctx["question"], ctx["cutoff"], ctx["comparison_rule"])
        sources = {
            k: {**p, "proof": {"locator": p["locator"]}}
            for k, p in ctx["passages"].items()
        }
        notes = workflow.OutlookNotes.model_validate(material["notes"])
        revised = workflow.verified_forecasts(
            notes, ctx["needs"], task, sources, ctx["calculations"]
        )
        rows.append(
            {
                "case": folder.parent.name,
                "original_checkpoint": key,
                "original_code": revision,
                "proposed_scopes": [n.need for n in notes.hypotheses],
                "original_writer_scopes": material["original_writer_scopes"],
                "revised_writer_scopes": [n["need"] for n in revised],
            }
        )
    return {
        "additional_provider_calls": 0,
        "measures_forecast_accuracy": False,
        "cases": rows,
    }


if __name__ == "__main__":
    from evaluations.financegym_v2.__main__ import offline
    from scripts.sol_baseline import json_bytes

    offline()
    print(json_bytes(replay()).decode(), end="")
