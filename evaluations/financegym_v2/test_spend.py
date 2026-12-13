"""Reconcile V2 test calls and guard the shared USD 4 authorization."""

import argparse
import json
import re
from contextlib import ExitStack, contextmanager
from decimal import Decimal

from scripts.run_checkpoint import load, load_receipt, own_run, publish, receipt_path
from scripts.sol_baseline import fingerprint, json_bytes
from scripts.team_meter import verify_ledger

from . import checkpoint
from .evidence import ROOT

RUNS = ROOT.parents[1] / "runs/financegym-v2"
ARCHIVE = ROOT / "research/test-charges.json"
TEST_LIMIT = Decimal(4)
TARGET = r"nov26/[A-Za-z0-9_-]+-pilot"
ASSIGNMENT = rf"(?:paired|{TARGET})/[A-Za-z0-9_-]+/(?:team|single)"


def _digest(value):
    return fingerprint(json_bytes(value))


def _ids(pair):
    response, request = pair["response_id"], pair["request_id"]
    if (
        not isinstance(response, str)
        or not response
        or response.strip() != response
        or (
            request is not None
            and (
                not isinstance(request, str)
                or not request
                or request.strip() != request
            )
        )
    ):
        raise ValueError("Missing or invalid provider identity")
    return fingerprint(response.encode()), fingerprint(
        request.encode()
    ) if request else None


def _charge(folder, root):
    path = folder.relative_to(root).as_posix()
    if not re.fullmatch(ASSIGNMENT, path):
        raise ValueError("Invalid V2 test assignment path")
    record = load(folder / "run.json")
    ticket = record["ticket"]
    if (ticket["arm"], ticket["case"]) != (folder.name, folder.parent.name):
        raise ValueError("Test assignment path differs from its registered ticket")
    # Validate the specification without replaying or modifying a paid assignment.
    record = checkpoint.saved_record(folder, ticket)
    settled, pending = verify_ledger(record, partial=True)
    state = record["state"]
    if state in checkpoint.TERMINAL:
        if pending:
            raise ValueError("Finalized test has unconfirmed dispatches")
        checkpoint.terminal_result(folder, record)
    elif state not in {"running", "needs_reconciliation"}:
        raise ValueError("Unknown test checkpoint state")
    journal = folder / "receipts"
    if journal.is_symlink():
        raise ValueError("Invalid private receipt directory")
    expected = {receipt_path(folder, stage) for stage in record["calls"]}
    if set(journal.glob("*.json")) - expected:
        raise ValueError("Orphaned V2 test receipt")
    operator_path = folder / "provider-ids.json"
    operator = (
        load(operator_path)
        if operator_path.exists() or operator_path.is_symlink()
        else {}
    )
    if set(operator) - record["calls"].keys():
        raise ValueError("Unmatched V2 test operator identifiers")
    responses, requests = [], []
    for stage, call in record["calls"].items():
        file = receipt_path(folder, stage)
        if stage in pending and not file.exists() and not file.is_symlink():
            if stage in operator or "provider" in call:
                raise ValueError("Unconfirmed dispatch lacks its private receipt")
            continue
        receipt = load_receipt(file)
        ids = receipt["ids"]
        if (
            receipt["checkpoint_id"] != record["checkpoint_id"]
            or receipt["stage"] != stage
            or receipt["request_sha256"] != call["request_sha256"]
            or _digest(ids) != receipt["provider"]["ids_sha256"]
            or (stage in operator and operator[stage] != ids)
        ):
            raise ValueError("Invalid test-generation receipt or provider identity")
        if stage not in pending and (
            stage not in operator
            or receipt["provider"] != call["provider"]
            or _digest(receipt) != call["receipt_sha256"]
            or ("output" in call) != ("output" in receipt)
            or call.get("output") != receipt.get("output")
        ):
            raise ValueError("Settled test generation differs from its private receipt")
        response, request = _ids(ids)
        responses.append(response)
        if request:
            requests.append(request)
    return fingerprint(record["checkpoint_id"].encode()), {
        "path": path,
        "state": state,
        "settled": str(settled),
        "held": str(sum(pending.values(), Decimal(0))),
        "calls": len(record["calls"]),
        "evidence_sha256": _digest(record),
        "responses": sorted(responses),
        "requests": sorted(requests),
    }


def charges(root):
    found = {}
    if root.is_symlink() or (root / "nov26").is_symlink():
        raise ValueError("Invalid V2 test directory")
    for tranche in [root / "paired", *sorted((root / "nov26").glob("*-pilot"))]:
        if tranche.is_symlink() or (tranche.exists() and not tranche.is_dir()):
            raise ValueError("Invalid test tranche directory")
        for case in sorted(tranche.glob("*")):
            if case.is_symlink():
                raise ValueError("Invalid test case directory")
            if not case.is_dir():
                continue
            for folder in sorted(case.iterdir()):
                if folder.is_symlink():
                    raise ValueError("Invalid test assignment directory")
                if not folder.is_dir():
                    if folder.name in {"run.json", "provider-ids.json", "result.json"}:
                        raise ValueError("Misplaced test checkpoint artifact")
                    continue
                if not (folder / "run.json").exists():
                    if any(folder.iterdir()) and (
                        folder.name in {"single", "team", "receipts"}
                        or any(
                            (folder / name).exists()
                            for name in ("provider-ids.json", "receipts", "result.json")
                        )
                    ):
                        raise ValueError(
                            "Test assignment contains files without a checkpoint"
                        )
                    continue
                key, row = _charge(folder, root)
                if key in found:
                    raise ValueError("Duplicate V2 test checkpoint")
                found[key] = row
    return found


def _summary(rows):
    return {
        "settled_estimate_usd": str(
            sum((Decimal(r["settled"]) for r in rows.values()), Decimal(0))
        ),
        "outstanding_usd": str(
            sum((Decimal(r["held"]) for r in rows.values()), Decimal(0))
        ),
        "calls": sum(r["calls"] for r in rows.values()),
        "assignments": len(rows),
    }


def _unique(rows):
    for field in ("path", "responses", "requests"):
        seen = set()
        for row in rows.values():
            values = [row[field]] if field == "path" else row[field]
            for value in values:
                if value in seen:
                    raise ValueError(f"Duplicated test {field} across the ledger")
                seen.add(value)


def _archived(path):
    envelope = load(path)
    rows = envelope["assignments"]
    if envelope.get("version") != 1 or envelope["sha256"] != _digest(rows):
        raise ValueError("Archived test ledger checksum changed")
    for key, row in rows.items():
        if not all(
            re.fullmatch("[0-9a-f]{64}", h)
            for h in (key, row["evidence_sha256"], *row["responses"], *row["requests"])
        ):
            raise ValueError("Invalid archived test generation digest")
        amount = Decimal(row["settled"])
        if (
            not re.fullmatch(ASSIGNMENT, row["path"])
            or row["state"] not in checkpoint.TERMINAL
            or not amount.is_finite()
            or amount < 0
            or Decimal(row["held"]) != 0
            or type(row["calls"]) is not int
            or row["calls"] != len(row["responses"])
            or len(row["requests"]) > row["calls"]
            or (amount > 0 and not row["calls"])
        ):
            raise ValueError("Invalid archived test charge")
    if envelope["totals"] != _summary(rows):
        raise ValueError("Archived test totals differ from assignments")
    _unique(rows)
    return rows


def _merged(root, archive):
    saved, live = _archived(archive), charges(root)
    for key in saved.keys() & live.keys():
        if saved[key] != live[key]:
            raise ValueError("Archived test charges differ from current receipts")
    rows = saved | live
    _unique(rows)
    return rows, live


def report(root=RUNS, archive=ARCHIVE, *, require_terminal=False):
    """Include verified past tests even when the private run folders are absent."""
    rows, _ = _merged(root, archive)
    if require_terminal and any(
        row["state"] not in checkpoint.TERMINAL for row in rows.values()
    ):
        raise ValueError("Unfinished test dispatch must be reconciled first")
    return _summary(rows)


@contextmanager
def project_guard(root=RUNS):
    """Serialize additional paid launches with each other and the original paired pilot."""
    if root.is_symlink():
        raise ValueError("Invalid project lock directory")
    root.mkdir(parents=True, exist_ok=True)
    with own_run(root):
        primary = root / "paired"
        primary.mkdir(exist_ok=True)
        with own_run(primary):
            yield


@contextmanager
def test_budget(remaining, *, tranche, root=RUNS, archive=ARCHIVE):
    """Hold throughout a funded test. Caller owns the tranche lock and enforces its residual caps."""
    relative = tranche.relative_to(root).as_posix()
    if not re.fullmatch(TARGET, relative):
        raise ValueError("Untracked test tranche")
    if (
        not isinstance(remaining, Decimal)
        or not remaining.is_finite()
        or remaining <= 0
    ):
        raise ValueError("Invalid remaining test commitment")
    with project_guard(root):
        check_commitment(relative, remaining, root, archive)
        yield


def check_commitment(relative, remaining, root=RUNS, archive=ARCHIVE):
    """Check all V2 commitments while the caller holds the primary project lock."""
    if not isinstance(remaining, Decimal) or not remaining.is_finite() or remaining < 0:
        raise ValueError("Invalid remaining test commitment")
    rows, live = _merged(root, archive)
    for key, row in rows.items():
        target = row["path"].startswith(relative + "/")
        if target and key not in live:
            raise ValueError(
                "Restore archived test checkpoints before resuming this tranche"
            )
        if Decimal(row["held"]) or (
            not target and row["state"] not in checkpoint.TERMINAL
        ):
            raise ValueError("Unfinished test dispatch must be reconciled first")
    settled = sum((Decimal(row["settled"]) for row in rows.values()), Decimal(0))
    if root == RUNS and remaining:
        # Legacy tests keep their separate USD 4 sublimit and may not spend the
        # same remaining project headroom as the sealed development tranche.
        from evaluations.financegym.spend import report as historical

        from . import development_spend, preparation_spend

        history = historical()
        comparison = development_spend.report()
        exposure = (
            Decimal(history["settled_estimate_usd"])
            + Decimal(history["outstanding_usd"])
            + settled
            + Decimal(preparation_spend.require_reconciled()["settled_estimate_usd"])
            + Decimal(comparison["settled_estimate_usd"])
            + Decimal(comparison["outstanding_usd"])
        )
        if exposure + remaining > Decimal("142.938364275"):
            raise ValueError(
                "Legacy test exceeds remaining cumulative project authority"
            )
    if settled + remaining > TEST_LIMIT:
        raise ValueError("Cumulative V2 tests would exceed the USD 4 limit")
    return sum(
        (
            Decimal(row["settled"])
            for row in rows.values()
            if not row["path"].startswith(relative + "/")
        ),
        Decimal(0),
    )


def seal(root=RUNS, archive=ARCHIVE):
    """Atomically record verified terminal tests. Earlier archived assignments are retained."""
    with project_guard(root), ExitStack() as locks:
        for tranche in sorted((root / "nov26").glob("*-pilot")):
            locks.enter_context(own_run(tranche))
        rows, _ = _merged(root, archive)
        if any(row["state"] not in checkpoint.TERMINAL for row in rows.values()):
            raise ValueError("Cannot seal an unfinished test assignment")
        snapshot = {
            "version": 1,
            "sha256": _digest(rows),
            "assignments": rows,
            "totals": _summary(rows),
        }
        publish(archive, json_bytes(snapshot))
        return snapshot["totals"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--seal",
        action="store_true",
        help="Save verified terminal charges to the portable audit",
    )
    print(json.dumps(seal() if parser.parse_args().seal else report(), indent=2))
