"""Check the dated development supplements against the same finite project balance."""

from decimal import Decimal as D
from typing import NamedTuple

from scripts.run_checkpoint import load, load_receipt, receipt_path
from scripts.sol_baseline import json_bytes
from scripts.sol_provider import ASTRA, LUNA, MODEL, reservation_cost, usage_cost
from scripts.team_meter import verify_ledger

from . import model_meter, screen_spend
from .evidence import digest
from .quality_account import pinned, require

NAME = "TT-POOL-20261213-95-fresh"
CLOSED = (
    "9fb8d4367a0f36c7ea2c0b11eb65bc81427da63eac0648731d8b23a415d46497",
    "9fe4019f3c8593085e05584b61cd8e5028368cca719871ba095dc180f94c12fa",
    "88eabcb4f98f9aeba73ee7baba2e4bb2878dcd1d34710bbb31ac99148f4a5b1c",
    "da8d993e9c531a1674af1f1aff6f50ec91bdfcedf1cbe9c456c9ea562bd02c47",
    "b09dcb4c3eb1f326a871adf3135b962deb8d979dbfa582cbd53e76cc622f06bc",
    "458f4ed409300689ffc17701c736598c06cd02da6fe0442f6e94536c08cbbde4",
    "3de09001884b313d3988c58e351455f83046255893615f58b908edc9df3ade78",
    "a363f4b3242901b2c361afa233020c2455a0e3811bf046226f3adaf4cc7a839f",
    "9eac509d00269ebf31ba7cc7f13cb61954d95ec872325658d11683f8fbed9044",
    "b964ab8e7327e1d6a2a537adc85bb29c07612f480780b9c7b2b84bac42537e4b",
    "ca595f8f2658dd89ed4cfb2bd59f6be4eca0ff438c9761ea254636c1b8080a1b",
    "6743f79c852e8e75c2fbcea3eea06bebeba90b6c463889a9abcdb78fb89174ef",
)


# The interrupted request has no receipt. Its one reservation remains fully
# encumbered even after the provider confirmed an overload. No retry or result.
STOPPED_PLAN = "d9fe49f0ef68ef53b88ef843a05268a59f991c070e92567dcf0d236ebe9f6759"
STOPPED_RUN = "16c346f0f1ccbce09eea9a98ef2e21c5c1b3df57a037749e0fe001ba44056e9c"
STOPPED_TRACE = "3439704c9f8ab75737e092c58c9c87c25024b012fd8c5102c26c260e25927720"
OBSERVATION = "5a752ced5f6db8da0116e4be147ef0fe7c72144f78c8cd20eda938416d12f226"
RETAINED = D("0.042365")
STAGE = "review.initial"


class FailedDispatch(NamedTuple):
    """A single service failure with a pinned maximum, never a spending credit."""

    registration: str
    case: str
    record: str
    trace: str
    stage: str
    maximum: D


def _failed_request(
    path, record, summary, pending, ticket, version, seen, *, incident=None
):
    """Require exact evidence for one recorded service failure."""
    if incident is None:
        incident = FailedDispatch(
            STOPPED_PLAN, "snacks", STOPPED_RUN, STOPPED_TRACE, STAGE, RETAINED
        )
    stage = incident.stage
    require(
        version == incident.registration
        and ticket["case"] == incident.case
        and ticket["arm"] == "adaptive"
        and summary["record"] == incident.record
        and summary["state"] == "interrupted"
        and not summary["result"]
        and summary["trace"] == incident.trace
        and summary["refused_stage"] == stage
        and record["state"] == "running"
        and record["events"][-1] == ["reserve", stage]
        and pending == {stage: incident.maximum}
        and D(summary["unpriced_max"]) == incident.maximum,
        "Unrecognised pending request",
    )
    request = record["calls"][stage]
    evidence = pinned(
        path / f"provider-request-{digest(stage.encode())}.json", incident.trace
    )
    ids = (evidence["client_request_id"], evidence["request_id"])
    require(
        evidence["http_status"] == 503
        and evidence["checkpoint_id"] == record["checkpoint_id"]
        and evidence["stage"] == stage
        and request["model"] == MODEL
        and all(ids)
        and ids[0] != ids[1]
        and not seen.intersection(ids)
        and evidence["request_sha256"] == request["request_sha256"]
        and "provider" not in request
        and "receipt_sha256" not in request
        and not receipt_path(path, stage).exists()
        and not receipt_path(path, stage).is_symlink()
        and incident.maximum
        == D(request["reservation_usd"])
        == reservation_cost(
            request["input_tokens_preflight"], request["max_output_tokens"], MODEL
        ),
        "Failed request evidence changed",
    )
    seen.update(ids)


def _meter(
    path, summary, ticket, version, seen, remaining, *, upgraded=False, incident=None
):
    record = pinned(path / "run.json", summary["record"])
    legacy = ticket["arm"] == "v1"
    verify = model_meter.verify_ledger if upgraded else verify_ledger
    estimate = model_meter.usage_cost if upgraded else usage_cost
    reserve = model_meter.reservation_cost if upgraded else reservation_cost
    paid, pending = verify(record, partial=True)
    if upgraded:
        require(
            bool(pending) == (incident is not None), "Unmatched development reservation"
        )
    if pending:
        _failed_request(
            path, record, summary, pending, ticket, version, seen, incident=incident
        )
    binding = record["assignment" if legacy else "ticket"]
    require(
        binding["registration"] == version
        and all(binding[k] == ticket[k] for k in ("case", "question", "cutoff", "arm"))
        and D(record["budget_usd"]) == remaining
        and D(summary["cost"]) == paid
        and paid + sum(pending.values(), D(0)) <= remaining
        and (bool(pending) or summary["state"] == record["state"]),
        "Unconfirmed case or inconsistent development spend",
    )
    if summary["result"]:
        result = pinned(path / "result.json", summary["result"])
        require(
            record["result_sha256"] == summary["result"]
            and result["cutoff"] == ticket["cutoff"],
            "Report differs from charged work",
        )
    else:
        require(
            (bool(pending) or (legacy and record["state"] == "failed"))
            and not (path / "result.json").exists(),
            "Missing answer",
        )
    calls = {r["stage"]: r for r in summary["calls"]}
    require(
        len(calls) == len(summary["calls"])
        and calls.keys() == record["calls"].keys() - pending.keys(),
        "Unreported generation",
    )
    ids = load(path / "provider-ids.json") if calls else {}
    require(
        ids.keys() == calls.keys()
        and not (path / "receipts").is_symlink()
        and {receipt_path(path, stage) for stage in calls}
        == set((path / "receipts").glob("*.json"))
        and {
            path / f"provider-request-{digest(stage.encode())}.json"
            for stage in record["calls"]
        }
        == set(path.glob("provider-request-*.json")),
        "Unexpected development dispatch or receipt",
    )
    for stage, c in record["calls"].items():
        if stage in pending:
            continue
        trace = load(path / f"provider-request-{digest(stage.encode())}.json")
        receipt = load_receipt(receipt_path(path, stage))
        service = (
            ASTRA
            if legacy
            else (LUNA if stage.startswith(("orchestrator.", "research.")) else MODEL)
        )
        if upgraded and not legacy:
            service = model_meter.stage_model(stage, ticket["arm"])
        require(
            digest(json_bytes(receipt))
            == c["receipt_sha256"]
            == calls[stage]["receipt"]
            and c["model"] == service
            and ids[stage] == receipt["ids"]
            and digest(json_bytes(ids[stage])) == c["provider"]["ids_sha256"]
            and trace["checkpoint_id"] == record["checkpoint_id"]
            and trace["stage"] == stage
            and trace["request_sha256"] == c["request_sha256"]
            and trace["client_request_id"]
            and trace["client_request_id"] not in seen
            and receipt["provider"] == c["provider"]
            and receipt["stage"] == stage
            and receipt.get("output") == c.get("output")
            and c["provider"]["usage"]["input_tokens"] <= c["input_tokens_preflight"]
            and c["provider"]["usage"]["output_tokens"] <= c["max_output_tokens"]
            and receipt["checkpoint_id"] == record["checkpoint_id"]
            and receipt["request_sha256"] == c["request_sha256"]
            and D(c["estimated_model_cost_usd"])
            == D(calls[stage]["cost"])
            == estimate(receipt["provider"], expected_model=service)
            <= D(c["reservation_usd"])
            == D(calls[stage]["reserve"])
            == reserve(c["input_tokens_preflight"], c["max_output_tokens"], service),
            "Unverified development receipt",
        )
        seen.add(trace["client_request_id"])
        for key in ("response_id", "request_id"):
            value = receipt["ids"].get(key)
            require(value and value not in seen, "Repeated development receipt")
            seen.add(value)
    return paid


def _screen_ids(root):
    """Prevent a receipt from the preceding, already verified screen being counted twice."""
    envelope = pinned(root / "TT-POOL-20261213-95.json", screen_spend.POOL)
    previous = pinned(
        root.parent / "dec14-last" / "all-attempts.json", screen_spend.SCREEN
    )
    ids = set()
    for folder in root.glob(envelope["screen"] + "*"):
        if not folder.is_dir():
            continue
        for rec in folder.rglob("receipts/*.json"):
            pair = load_receipt(rec)["ids"]
            ids.update((pair["request_id"], pair["response_id"]))
    require(len(ids) == 2 * previous["calls"], "Incomplete earlier screen identities")
    return ids


def reconcile(prior, root, *, checked_ids=None):
    """Recompute the charges on restart. A partial wave holds the balance."""
    path = root / NAME
    require(
        not path.is_symlink() and path.is_dir(), "Missing fresh development receipts"
    )
    folders = {f"wave-{i:02d}" for i in range(1, len(CLOSED) + 1)}
    require(
        folders and {p.name for p in path.iterdir()} == folders,
        "New or missing development work",
    )
    version = screen_spend.SCREEN
    seen = _screen_ids(root)
    held = D(0)
    for i, seal in enumerate(CLOSED, 1):
        folder = path / f"wave-{i:02d}"
        require(
            not folder.is_symlink() and folder.is_dir(), "Invalid development folder"
        )
        journal = pinned(folder / "close.json", seal)
        pinned(folder / "journal.json", seal)
        plan = pinned(folder / "registration.json", journal["registration"])
        require(
            journal["closed"]
            and not journal["pending"]
            and D(journal["reserved"]) == 0
            and not journal["unattempted"]
            and plan["previous"] == version
            and plan["pool"] == screen_spend.POOL
            and prior == D(plan["opening"])
            and len(plan["tickets"]) == len(journal["rows"])
            and {r["case"] for r in plan["tickets"]} == journal["rows"].keys(),
            "Unsettled or inconsistent cohort",
        )
        if i >= 8:
            amendment = (
                "2e4be4f60e09290091951b15287207cfb14e9621c51f634f93af544c9c44fa8e"
            )
            permission = pinned(
                root.parent / "dec14-fresh" / "development-scope.json", amendment
            )
            if i >= 10:
                for n, file, seal_id in (
                    (
                        10,
                        "development-numeric.json",
                        "36257859149dd77f16df4103a417facd085ded024b333a9cefd95b89ba5b59d4",
                    ),
                    (
                        11,
                        "development-transfer.json",
                        "81248c56a1a969465dfa075c60bc162da61655525efa52ea76e08e50871fff5d",
                    ),
                    (
                        12,
                        "development-reassessment.json",
                        "3ffefb535a8abf3d40739caf3966427ab5b338d25df3a95ca7e9dc75706ee51b",
                    ),
                ):
                    if n > i:
                        break
                    permission = pinned(root.parent / "dec14-fresh" / file, seal_id)
                    require(
                        permission["parent"] == amendment, "Unlinked scope amendment"
                    )
                    amendment = seal_id
                require(
                    sum(D(t["cap_usd"]) for t in plan["tickets"])
                    == D(permission["ceiling_for_this_test"]),
                    "Invalid supplemental development group",
                )
            require(
                plan["amendment"] == amendment
                and permission["pool"] == screen_spend.POOL
                and permission["planned"].get(str(i)) == plan["cases"]
                and D(permission["maximum"]) == D(95)
                and D(permission["recovery_protection"]) == screen_spend.CONTINGENCY
                and plan["protected"] == permission["recovery_protection"],
                "Development scope changed",
            )
        if journal["registration"] == STOPPED_PLAN:
            require(
                i == 10
                and not held
                and journal["retained_ticket"] == "snacks"
                and D(journal["retained_usd"]) == RETAINED
                and journal["previous_stop"]
                == "733b031f265a379e45f76d03e5a1380ed5b1722557064fda7ffcc7daa651a67f",
                "Missing reserved cost",
            )
            saved = pinned(folder / "resumption.json", journal["continuation"])
            receipt = pinned(
                root.parent
                / "dec14-fresh"
                / "provider-2305"
                / "operator-observation.json",
                OBSERVATION,
            )
            require(
                receipt["trace"] == STOPPED_TRACE
                and receipt["status"] == 503
                and receipt["filter"] == MODEL
                and receipt["run"] == STOPPED_RUN
                and saved["proof"]["dashboard"] == OBSERVATION
                and D(saved["proof"]["retained_usd"])
                == D(receipt["retained_usd"])
                == RETAINED
                and set(saved["existing"]) == {"energy", "wireless"}
                and journal["rows"]["snacks"]["release"] is None,
                "Unverified service failure",
            )
            held = RETAINED
        else:
            require(not journal.get("retained_usd"), "Unexpected pending amount")
        if i > 10:
            require(
                D(plan["prior_upper_bound"]) == held
                and plan["incident_seal"] == CLOSED[9],
                "Prior hold omitted",
            )
        if journal.get("previous_stop"):
            recovery = bool(journal.get("recovery_decision"))
            name, key, before, old_digest, version_key = (
                (
                    "recovery-authority.json",
                    "recovery_decision",
                    "interruption.json",
                    "prior",
                    "original",
                )
                if recovery
                else (
                    "resumption.json",
                    "continuation",
                    f"before-resume-{i:02d}.json",
                    "old",
                    "reg",
                )
            )
            resume = pinned(folder / name, journal[key])
            original = pinned(
                root.parent / "dec14-fresh" / before, journal["previous_stop"]
            )
            require(
                resume[old_digest] == journal["previous_stop"]
                and resume[version_key]
                == original["registration"]
                == journal["registration"]
                and not original["closed"]
                and original["pending"]
                and not journal.get("stop")
                and all(
                    journal["rows"][k] == row for k, row in original["rows"].items()
                ),
                "Mismatched development continuation",
            )
            if not recovery:
                for label, entry in resume["existing"].items():
                    attempt = journal["rows"][label]["attempts"]["primary"]
                    require(
                        label in original["pending"]
                        and sorted(entry["committed"])
                        == sorted(
                            x["stage"]
                            for x in attempt["calls"][: len(entry["committed"])]
                        )
                        and D(entry["spend"])
                        == sum(
                            D(x["cost"])
                            for x in attempt["calls"][: len(entry["committed"])]
                        ),
                        "Previously settled work changed",
                    )
        files = set()
        receipts = set()
        traces = set()
        subtotal = D(0)
        for ticket in plan["tickets"]:
            label = ticket["case"]
            row = journal["rows"][label]
            require(
                set(row["attempts"]) in ({"primary"}, {"primary", "recovery"}),
                "Unexpected attempt",
            )
            base = folder / label / label
            cost = D(0)
            for tag in ("primary", "recovery"):
                if tag not in row["attempts"]:
                    continue
                area = (base if tag == "primary" else base / "recovery") / ticket["arm"]
                files.add(area / "run.json")
                for r in row["attempts"][tag]["calls"]:
                    receipts.add(receipt_path(area, r["stage"]))
                    traces.add(
                        area / f"provider-request-{digest(r['stage'].encode())}.json"
                    )
                if row["attempts"][tag]["record"] == STOPPED_RUN:
                    traces.add(area / f"provider-request-{digest(STAGE.encode())}.json")
                cost += _meter(
                    area,
                    row["attempts"][tag],
                    ticket,
                    journal["registration"],
                    seen,
                    D(ticket["cap_usd"]) - cost,
                )
            require(
                cost == D(row["cost"]) <= D(row["peak"]) <= D(ticket["cap_usd"]),
                "Wrong case spending",
            )
            subtotal += cost
        prior += subtotal
        require(
            files == set(folder.rglob("run.json"))
            and receipts == set(folder.rglob("receipts/*.json"))
            and traces == set(folder.rglob("provider-request-*.json"))
            and subtotal == D(journal["settled"])
            and prior == D(journal["lifetime"])
            and prior + held + screen_spend.CONTINGENCY <= screen_spend.PROJECT_LIMIT,
            "Development totals do not reconcile",
        )
        version = seal
    require(held == RETAINED, "Missing service reservation")
    if checked_ids is not None:
        checked_ids.update(seen)
    return prior, held
