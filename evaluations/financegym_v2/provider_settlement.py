"""Reconcile only the ten sealed Luna reservations using the two original UTC days.

The provider's cost rows must explicitly have zero value for every Luna line.
Independently, authenticated activity must match the private journals in every
minute, including counts, inputs and outputs. No call is retried or marked
successful. Historical ledgers, published estimates and authorities are immutable.
"""

import csv
import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from io import StringIO

from evaluations.financegym import spend
from scripts.disney_hulu_case import read_saved_file
from scripts.run_checkpoint import load_receipt, receipt_path
from scripts.sol_baseline import PROJECT_ROOT, json_bytes
from scripts.sol_provider import LUNA
from scripts.team_meter import verify_ledger

from . import quality_account
from .evidence import digest
from .quality_account import pinned, require

RUNS = PROJECT_ROOT / "runs"
EVIDENCE = RUNS / "dec13-independent/usage"
# SHA-256 of the local inventory of the four authenticated CSV exports, the
# compatibility probe and the original journals. Never trust a replacement index.
INVENTORY = "734ccc501bfa20040b8fefe1a5b3ff674285c6ab8aa443933549f4a5f2dd42f9"
SNAPSHOT = "2c758ef91e13cf74b7b11a027c302382d4025de133d5a92a4bc122aeead2396e"
NOV, DEC = "2026-11-19", "2026-12-12"
COUNTS = {NOV: 614, DEC: 50}
LINES = ("input", "output", "cached input", "cache writes", "cache writes - 12hr")
HELD = {NOV: D("0.008229375"), DEC: D("0.001302125")}


def _export(files, day, prefix):
    name = f"{prefix}_{day}_{day}.csv"
    raw = read_saved_file(EVIDENCE / name)
    require(digest(raw) == files[name], "Changed provider export")
    rows = csv.DictReader(StringIO(raw.decode("utf-8-sig")), strict=True)
    require(
        rows.fieldnames and len(set(rows.fieldnames)) == len(rows.fieldnames),
        "Duplicate column",
    )
    result = list(rows)
    require(
        all(None not in r and None not in r.values() for r in result), "Bad CSV shape"
    )
    return result


def _integer(text):
    value = D(text)
    require(
        value.is_finite() and value >= 0 and value == int(value), "Invalid token count"
    )
    return int(value)


def _activity(day, rows, expected):
    """Match all 1,440 minutes including empty intervals. No residual is permitted."""
    start = int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp())
    require(len(rows) == 1440, "Missing activity minute")
    scope = set()
    totals = Counter()
    for i, row in enumerate(rows):
        minute = start + i * 60
        require(
            int(row["start_time"]) == minute and int(row["end_time"]) == minute + 60,
            "Discontinuous activity window",
        )
        if not row["num_model_requests"]:
            require(
                not any(v for k, v in row.items() if k.endswith("_tokens"))
                and not expected.get(minute),
                "Empty minute conflicts with evidence",
            )
            continue
        require(
            row["model"] == LUNA
            and row["batch"] == "False"
            and row["service_tier"] == "incentivized-tier"
            and row["api_key_id"]
            and row["project_id"]
            and row["user_id"],
            "Wrong activity scope or tier",
        )
        scope.add((row["api_key_id"], row["project_id"], row["user_id"]))
        count = _integer(row["num_model_requests"])
        inputs, outputs = _integer(row["input_tokens"]), _integer(row["output_tokens"])
        require(
            count > 0
            and inputs == _integer(row["input_uncached_tokens"])
            and inputs == _integer(row["input_text_tokens"])
            and outputs == _integer(row["output_text_tokens"])
            and not any(
                _integer(v)
                for k, v in row.items()
                if k.endswith("_tokens")
                and k != "input_uncached_tokens"
                and any(tag in k for tag in ("cache", "audio", "image"))
            ),
            "Unmatched usage category",
        )
        measured = Counter(requests=count, input=inputs, output=outputs)
        require(measured == expected.get(minute), "Unmatched provider activity")
        totals.update(measured)
    require(
        len(scope) == 1
        and totals["requests"] == COUNTS[day]
        and sum(expected.values(), Counter()) == totals,
        "Activity outside the closed scope",
    )
    return scope.pop(), totals


def _costs(day, rows, key, totals):
    """Positive evidence of the billed amount, independent of activity counts."""
    start = int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp())
    items = {}
    orgs = set()
    for row in rows:
        amount = D(row["amount_value"])
        require(
            row["api_key_id"] == key
            and row["organization_id"]
            and int(row["start_time"]) == start
            and int(row["end_time"]) == start + 86400
            and row["amount_currency"] == "usd"
            and row["quantity_unit"] == "tokens"
            and amount.is_finite()
            and amount >= 0,
            "Unexpected billing scope, unit, credit or date",
        )
        orgs.add(row["organization_id"])
        model, _, kind = row["line_item"].partition(", ")
        require(
            model in {LUNA, "gpt-6.2-sol", "gpt-6.2-astra", "gpt-6.1-terra"}
            and kind in LINES,
            "Unrecognised billing category",
        )
        if model == LUNA:
            require(
                kind not in items and amount.is_zero(), "Duplicate or charged Luna cost"
            )
            items[kind] = _integer(row["quantity"])
    require(
        len(orgs) == 1 and items == {k: totals[k] for k in LINES},
        "Missing or inconsistent cost lines",
    )
    return orgs.pop()


def _confirmed(folder, record, stage, call, ids):
    provider = call["provider"]
    if "receipt_sha256" in call:
        doc = load_receipt(receipt_path(folder, stage))
        require(
            digest(json_bytes(doc)) == call["receipt_sha256"]
            and doc["checkpoint_id"] == record["checkpoint_id"]
            and doc["stage"] == stage
            and doc["request_sha256"] == call["request_sha256"]
            and doc["provider"] == provider,
            "Changed generation receipt",
        )
        identity = doc["ids"]
        require(
            stage not in ids or ids[stage] == identity, "Conflicting saved identifiers"
        )
    else:
        identity = ids[stage]
    require(
        digest(json_bytes(identity)) == provider["ids_sha256"]
        and identity["response_id"]
        and identity["request_id"]
        and provider["model"] == LUNA,
        "Wrong provider receipt identity",
    )
    return identity


def _add(minutes, stamp, usage):
    minute = int(stamp.timestamp()) // 60 * 60
    require(
        usage["input_tokens_details"]["cached_tokens"] == 0
        and not usage["input_tokens_details"].get("cache_write_tokens", 0)
        and usage["input_tokens"] + usage["output_tokens"] == usage["total_tokens"],
        "Unmatched cached or non-text usage",
    )
    minutes.setdefault(minute, Counter()).update(
        requests=1, input=usage["input_tokens"], output=usage["output_tokens"]
    )


def _journal_index(inventory, preparation):
    archived = pinned(spend.SNAPSHOT, SNAPSHOT)["assignments"]
    remaining = {
        k: D(v["reserved_usd"]) for k, v in archived.items() if D(v["reserved_usd"])
    }
    quality = pinned(preparation / "quality-receipts.json", quality_account.CLOSED)
    disputed = dict(quality["dispatch_hold"])
    minutes = {NOV: {}, DEC: {}}
    holds = {NOV: [], DEC: []}
    seen, requests = {}, set()
    copies = 0
    for name, seal in inventory["files"].items():
        file = RUNS / name
        record = pinned(file, seal)
        created = datetime.fromisoformat(record["created_at"]).astimezone(UTC)
        day = created.date().isoformat()
        _, pending = verify_ledger(record, partial=True)
        directory = file.parent
        id_file = directory / "provider-ids.json"
        ids = json.loads(read_saved_file(id_file)) if id_file.exists() else {}
        if pending:
            require(
                all(record["calls"][k]["model"] == LUNA for k in pending),
                "Unrelated pending request",
            )
            if day == NOV:
                key = digest(record["checkpoint_id"].encode())
                require(
                    remaining.pop(key) == sum(pending.values(), D(0)),
                    "Legacy reservation mismatch",
                )
            else:
                slot = str(directory.relative_to(RUNS / "financegym-v2/dec12-quality"))
                held = disputed.pop(slot)
                require(
                    quality["rows"][slot]["run_hash"] == seal
                    and set(pending) == {held["stage"]}
                    and record["calls"][held["stage"]]["request_sha256"]
                    == held["request_sha256"]
                    and pending[held["stage"]] == D(held["reservation_usd"]),
                    "Preparation reservation mismatch",
                )
        for stage, call in record["calls"].items():
            if call["model"] != LUNA:
                continue
            if stage in pending:
                path = receipt_path(directory, stage)
                require(
                    "provider" not in call
                    and stage not in ids
                    and not path.exists()
                    and not path.is_symlink(),
                    "Resolve the recovered receipt first",
                )
                holds[day].append(pending[stage])
                continue
            identity = _confirmed(directory, record, stage, call, ids)
            key = digest(identity["response_id"].encode())
            signature = digest(json_bytes([record["created_at"], call]))
            if key in seen:
                require(seen[key] == signature, "Conflicting duplicate response")
                copies += 1
                continue
            require(identity["request_id"] not in requests, "Request identity reused")
            requests.add(identity["request_id"])
            seen[key] = signature
            stamp = created + timedelta(milliseconds=call["confirmed_ms"])
            _add(minutes[day], stamp, call["provider"]["usage"])
    require(
        not remaining
        and not disputed
        and copies == 7
        and len(seen) == 663
        and len(holds[NOV]) == 9
        and len(holds[DEC]) == 1
        and all(sum(holds[day], D(0)) == HELD[day] for day in COUNTS),
        "Missing, duplicated or unrelated holds",
    )
    # A separate compatibility probe has no workflow journal.
    probe = pinned(
        RUNS / "financegym-v2/dec12-contract/gpt-6-luna.json", inventory["probe"]
    )
    contract = json.loads(read_saved_file(preparation / "development-receipts.json"))
    rows = [c for c in contract["calls"] if c["model"] == LUNA]
    require(
        len(rows) == 1
        and rows[0]["response_hash"] == digest(probe["id"].encode())
        and rows[0]["response_hash"] not in seen
        and rows[0]["provider"]["usage"] == probe["usage"]
        and probe["model"] == LUNA,
        "Unmatched or duplicated probe",
    )
    _add(minutes[DEC], datetime.fromtimestamp(probe["created_at"], UTC), probe["usage"])
    return minutes


def verify():
    """Require both original provider exports and the full receipt population on each check."""
    if not (EVIDENCE / "manifest.json").is_file():
        raise ValueError(
            "Reconcile the open preparation dispatch before any new funded work"
        )
    from . import preparation_spend

    inventory = pinned(EVIDENCE / "manifest.json", INVENTORY)
    require(
        inventory["format"] == 1
        and len(inventory["provider"]) == 4
        and len(inventory["files"]) == 153,
        "Invalid settlement inventory",
    )
    preparation_spend.contract()
    minutes = _journal_index(inventory, preparation_spend.BASE)
    scopes = set()
    for day in COUNTS:
        keyscope, totals = _activity(
            day, _export(inventory["provider"], day, "completions_usage"), minutes[day]
        )
        org = _costs(
            day, _export(inventory["provider"], day, "cost"), keyscope[0], totals
        )
        scopes.add((org, *keyscope))
    require(len(scopes) == 1, "Provider scope changed across days")
    return {
        "basis": "Whole-day key and model costs, all five lines explicitly zero. Complete minute-level token and request reconciliation.",
        "minutes_checked": 2880,
        "unique_generations": sum(COUNTS.values()),
        "reservations_accounted_for": 10,
        "legacy_reserved_usd": str(HELD[NOV]),
        "preparation_reserved_usd": str(HELD[DEC]),
        "incremental_charge_usd": "0",
        "unmatched_usd": "0",
        "new_authority_usd": "0",
    }


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2, sort_keys=True))
