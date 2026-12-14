"""Verify a paired assignment before using its report or spending against its budget."""

from decimal import Decimal

from pydantic import ValidationError

from scripts.disney_hulu_case import CaseError
from scripts.research_team import check_configuration
from scripts.run_checkpoint import load, load_receipt, publish, receipt_path
from scripts.sol_baseline import json_bytes
from scripts.sol_provider import BudgetExhausted

from .evidence import day, digest
from .model_meter import recorded_output, truncated, verified_limit, verify_ledger
from .web_session import PendingSearch, WebSession
from .workflow import ModelContractError, Task, release, research

TERMINAL = {"complete", "qualified", "withheld", "failed"}


def failed(task, reason):
    return {**task.public(), "state": "failed", "reasons": {"assignment": [reason]}}


def configuration(ticket, corpus):
    if isinstance(corpus, WebSession):
        if ticket.get("source_mode") != "public-web" or (
            ticket["question"],
            ticket["cutoff"],
        ) != (corpus.task.question, corpus.task.cutoff):
            raise ValueError("Web task conflicts with the registered evidence mode")
        source_sha = corpus.policy
    elif ticket.get("source_mode") == "public-web" or any(
        day(p.available) > day(ticket["cutoff"]) for p in corpus
    ):
        raise ValueError("Pilot corpus was not prefiltered")
    else:
        source_sha = digest(json_bytes([p.public() for p in corpus]))
    return {
        "experiment": "financegym-v2-paired",
        "ticket": ticket,
        "corpus_sha256": source_sha,
    }


def saved_record(folder, ticket):
    if folder.is_symlink() or folder.parent.is_symlink():
        raise CaseError("Invalid pilot assignment directory")
    path = folder / "run.json"
    if not path.exists():
        if folder.exists() and any(folder.iterdir()):
            raise CaseError("Assignment has files without a run checkpoint")
        return None
    record = load(path)
    if (
        record.get("run_id") != ticket["arm"]
        or not record.get("checkpoint_id")
        or not record.get("specification_sha256")
        or Decimal(record["budget_usd"]) != Decimal(ticket["cap_usd"])
    ):
        raise CaseError("Invalid registered pilot identity or cap")
    check_configuration(
        record,
        {
            "experiment": "financegym-v2-paired",
            "ticket": ticket,
            "corpus_sha256": record["corpus_sha256"],
        },
    )
    return record


def billed_output_failure(folder, record):
    """Recognize only a fully settled, receipt-backed failure of the final sequential call."""
    if not record["events"] or record["events"][-1][0] != "settle":
        return None
    last = record["events"][-1][1]
    final = record["calls"][last]
    # A fully accounted limit has a continuation. Do not misclassify a
    # failure in the following count or lookup as a failed generation.
    if truncated(final):
        return None
    if "output" in final or final["provider"]["status"] not in {
        "completed",
        "incomplete",
        "failed",
        "cancelled",
    }:
        return None
    _, pending = verify_ledger(record, partial=True)
    if pending:
        return None
    ids = load(folder / "provider-ids.json")
    journal = folder / "receipts"
    if (
        journal.is_symlink()
        or set(ids) != set(record["calls"])
        or set(journal.glob("*.json"))
        != {receipt_path(folder, stage) for stage in record["calls"]}
    ):
        raise CaseError("Incomplete private receipt journal for billed assignment")
    for stage, call in record["calls"].items():
        receipt = load_receipt(receipt_path(folder, stage))
        provider = call["provider"]
        if (
            receipt["checkpoint_id"] != record["checkpoint_id"]
            or receipt["stage"] != stage
            or receipt["request_sha256"] != call["request_sha256"]
            or receipt["ids"] != ids[stage]
            or digest(json_bytes(ids[stage])) != provider["ids_sha256"]
            or receipt["provider"] != provider
            or digest(json_bytes(receipt)) != call["receipt_sha256"]
        ):
            raise CaseError("Private receipt differs from billed assignment")
        if stage == last:
            if "output" in receipt or not receipt.get("output_error"):
                raise CaseError("No verified provider output error")
        elif truncated(call):
            if not verified_limit(call, receipt):
                raise CaseError("Changed output-limit receipt")
        elif (
            provider["status"] != "completed"
            or "output" not in call
            or call["output"] != receipt.get("output")
        ):
            raise CaseError("Earlier provider output differs from its receipt")
    return f"{last}: {final['provider']['status']} response without usable output"


def restore(meter):
    try:
        meter.restore()
    except CaseError:
        failure = billed_output_failure(meter.directory, meter.record)
        if failure is None:
            raise
        return failure
    return None


def terminal_result(folder, record):
    result = load(folder / "result.json")
    ticket = record["ticket"]
    if (
        result["state"] != record["state"]
        or result["question"] != ticket["question"]
        or result["cutoff"] != ticket["cutoff"]
        or result["comparison_rule"] is not None
        or digest(json_bytes(result)) != record.get("result_sha256")
    ):
        raise CaseError("Saved result does not match the registered assignment receipt")
    if result["state"] in {"complete", "qualified"}:
        release(result)
    return result


def finish(meter, result):
    state = result["state"]
    if state in {"complete", "qualified"}:
        release(result)
    paid, pending = verify_ledger(meter.record, partial=state == "failed")
    if pending:
        raise CaseError("Pilot has pending reservations")
    data = json_bytes(result)
    intent = {"state": state, "sha256": digest(data)}
    if state == "failed":
        # A rejected reservation has no generation to replay. Preserve its terminal decision.
        intent["reasons"] = result["reasons"]
    previous = meter.record.get("finishing")
    if previous is None:
        meter.record["finishing"] = intent
        meter.save()
    elif intent != previous:
        raise CaseError("Replayed result differs from the saved release decision")
    path = meter.directory / "result.json"
    if path.exists():
        if json_bytes(load(path)) != data:
            raise CaseError("Existing result differs from verified replay")
    else:
        publish(path, data)
    del meter.record["finishing"]
    meter.record.update(state=state, result_sha256=intent["sha256"])
    meter.save()
    return result, paid


def replay(record, corpus, result):
    """Check saved request order and reproduce published text without a provider."""
    if result is not None and result["state"] == "failed":
        return result
    ticket = record["ticket"]
    task = Task(ticket["question"], ticket["cutoff"])
    stages = iter(
        stage for event, stage in record["events"] if event in {"reserve", "skip"}
    )

    class NeedsDispatch(Exception):
        pass

    def recorded(stage, prompt, limit, *, keep_usd=None):
        expected = next(stages, None)
        if expected is None:
            raise NeedsDispatch
        if stage != expected:
            raise CaseError("Saved request order changed")
        return recorded_output(
            (record["calls"].get(stage) or record.get("skipped_calls", {})[stage]),
            stage,
            prompt,
            limit,
            keep_usd,
        )

    def search(jobs, cutoff):
        return corpus

    discover = corpus.bind(record) if isinstance(corpus, WebSession) else search
    try:
        rebuilt = research(task, discover, recorded, arm=ticket["arm"])
    except PendingSearch:
        if result is not None or next(stages, None) is not None:
            raise CaseError(
                "A billed request lacks its preceding web search receipt"
            ) from None
        return
    except NeedsDispatch:
        if result is not None:
            raise CaseError("Final report lacks a recorded request") from None
        return
    except (ModelContractError, ValidationError, BudgetExhausted) as exc:
        if result is not None or next(stages, None) is not None:
            raise CaseError(
                "Invalid output in a released or inconsistent checkpoint"
            ) from None
        # Interrupted after a billed invalid response, before saving the failed row.
        return failed(task, type(exc).__name__)
    if (
        next(stages, None) is not None
        or result is not None
        and json_bytes(rebuilt) != json_bytes(result)
    ):
        raise CaseError("Saved report or request count differs from offline replay")
    return rebuilt


def inspect(meter):
    """Reconcile disk receipts without a transport, even for previously finished rows."""
    folder, record = meter.directory, meter.record
    error = restore(meter)
    state = record["state"]
    if state not in TERMINAL | {"running", "needs_reconciliation"}:
        raise CaseError("Unknown pilot checkpoint state")
    if state not in TERMINAL and "result_sha256" in record:
        raise CaseError("A sealed result has a nonterminal checkpoint state")
    intent = record.get("finishing")
    if intent is not None:
        if state in TERMINAL or intent["state"] not in TERMINAL:
            raise CaseError("Invalid saved release decision")
        if (folder / "result.json").exists():
            proposed = terminal_result(
                folder,
                {**record, "state": intent["state"], "result_sha256": intent["sha256"]},
            )
            finish(meter, proposed)
        elif intent["state"] == "failed":
            task = Task(record["ticket"]["question"], record["ticket"]["cutoff"])
            finish(
                meter,
                {**task.public(), "state": "failed", "reasons": intent["reasons"]},
            )
        state = record["state"]
    result = terminal_result(folder, record) if state in TERMINAL else None
    if error and result and state != "failed":
        raise CaseError("A billed output failure cannot have a released report")
    paid, pending = verify_ledger(record, partial=state == "failed" or result is None)
    if pending:
        raise CaseError("Pilot has pending reservations")
    return result, paid, error
