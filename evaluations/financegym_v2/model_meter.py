"""V2 standard-rate accounting, independent of the signed V1 rate card.

The accounting paths derive from scripts.team_meter and scripts.sol_provider.
We inherit recovery, storage and evidence verification from the original meter.
The original module and its process-wide price map are frozen for V1 replay.
All provider IDs, request hashes and receipt model names remain literal.
"""

import re
from decimal import Decimal
from pathlib import Path
from threading import Lock
from time import perf_counter

from scripts.disney_hulu_case import CaseError
from scripts.run_checkpoint import (
    PauseRequested,
    load,
    load_receipt,
    publish,
    receipt_path,
    save_receipt,
)
from scripts.sol_baseline import (
    PROJECT_ROOT,
    fingerprint,
    generation_request,
    json_bytes,
)
from scripts.sol_gateway import check_usage
from scripts.sol_provider import (
    LUNA,
    MAX_OUTPUT_TOKENS,
    MILLION,
    MODEL,
    BudgetExhausted,
    OpenAIResponses,
    nonnegative_integer,
    project_key,
)
from scripts.sol_provider import (
    MODEL_RATES as ORIGINAL_RATES,
)
from scripts.team_meter import (
    Meter as FrozenMeter,
)
from scripts.team_meter import (
    check_decision_order,
    event_time,
)
from scripts.team_meter import provider_receipt as original_receipt
from scripts.team_meter import (
    recorded_output as original_output,
)

from .prompt_packet import review_request

ASTRA_63 = "gpt-6.3-astra"
# https://developers.openai.com/api/docs/models/gpt-6.3-astra
MODEL_RATES = {
    **ORIGINAL_RATES,
    ASTRA_63: {
        "ordinary_input": "8.00",
        "cached_input": "0.40",
        "cache_write_30m": "10.00",
        "output": "40.00",
    },
}


def stage_model(stage, arm):
    """Use these bindings for new adaptive jobs only. Keep comparison controls fixed."""
    if arm not in {"single", "team", "adaptive"}:
        raise CaseError("Unknown research workflow")
    role = stage.removesuffix(".format")
    if role in {
        "orchestrator.plan",
        "orchestrator.additions",
        "orchestrator.correct",
        "research.evidence",
        "research.arithmetic",
        "research.arithmetic_repair",
    }:
        return MODEL if arm == "single" else LUNA
    if role in {"review.initial", "review.recheck", "forecast.analyze"}:
        return ASTRA_63 if arm == "adaptive" else MODEL
    if arm == "adaptive" and stage == "research.supplement":
        return LUNA
    if arm == "adaptive" and stage == "lead.memo_repair":
        return MODEL
    if role in {"lead.memo", "lead.revise"}:
        return MODEL
    raise CaseError("Unknown research role")


TRUNCATED = object()


def _output_conflict(body):
    """Check envelope and item signals before the shared parser drops item metadata."""
    limited = body.get("status") == "incomplete" and body.get("incomplete_details") == {
        "reason": "max_output_tokens"
    }

    def invalid(item):
        if not isinstance(item, dict):
            return True
        status = item.get("status", "completed")
        if status is None and item.get("type") == "reasoning":
            status = "completed"
        return (
            item.get("type") in ("error", "refusal", "incomplete")
            or item.get("error") is not None
            or item.get("refusal") is not None
            or (status != "completed" and not (limited and status == "incomplete"))
            or (
                item.get("incomplete_details") is not None
                and not (
                    limited
                    and status == "incomplete"
                    and item["incomplete_details"] == body["incomplete_details"]
                )
            )
        )

    if invalid(body) or not isinstance(body.get("output", []), list):
        return True
    for item in body.get("output", []):
        if invalid(item):
            return True
        parts = item.get("content", [])
        if parts is None and item.get("type") == "reasoning":
            continue
        if not isinstance(parts, list) or any(invalid(part) for part in parts):
            return True
    return False


def provider_receipt(record, stage, call, response, tools, when):
    """Preserve usage and IDs. Never persist or retry a disputed completion."""
    receipt = original_receipt(record, stage, call, response, tools, when)
    if _output_conflict(response.body):
        receipt.pop("output", None)
        provider = receipt["provider"]
        provider["output_conflict"] = True
        # Unrecognised detail payloads can contain private error text.
        if provider.get("incomplete_details") not in (
            {"reason": "max_output_tokens"},
            {"reason": "content_filter"},
        ):
            provider.pop("incomplete_details", None)
        receipt["output_error"] = "Conflicting or unsuccessful provider output"
    return receipt


def _conflicted(provider):
    # Older receipts retain the top-level incomplete_details but no item status.
    return (
        "output_conflict" in provider
        or provider.get("error") is not None
        or provider.get("refusal") is not None
        or (
            provider.get("status") == "completed"
            and provider.get("incomplete_details") is not None
        )
    )


def truncated(call):
    """A settled output limit is neither a refusal nor an unknown dispatch."""
    p = call.get("provider", {})
    return (
        call.get("discarded") == "max_output_tokens"
        and "output" not in call
        and not _conflicted(p)
        and p.get("status") == "incomplete"
        and p.get("incomplete_details") == {"reason": "max_output_tokens"}
        and p.get("usage", {}).get("output_tokens") == call["max_output_tokens"]
        and bool(call.get("receipt_sha256"))
    )


def verified_limit(call, receipt):
    """Require the same usable billing identities on live settlement and resume."""
    return (
        truncated(call)
        and "output" not in receipt
        and bool(receipt.get("output_error"))
        and all(
            isinstance(receipt["ids"].get(k), str) and receipt["ids"][k].strip()
            for k in ("request_id", "response_id")
        )
    )


def recorded_output(call, stage, prompt, limit, keep_usd=None):
    provider = call.get("provider", {})
    if _conflicted(provider) or (
        "output" in call and provider and provider.get("status") != "completed"
    ):
        raise CaseError("Conflicting provider output cannot be replayed")
    if prompt.get("model") == ASTRA_63:
        prompt = review_request(stage, prompt)
    if not truncated(call):
        return original_output(call, stage, prompt, limit, keep_usd)
    # Still check the exact original prompt, grant, model and protected reserve.
    # The sentinel exists only in memory. Partial text is never persisted or read.
    return original_output(
        {**call, "output": TRUNCATED}, stage, prompt, limit, keep_usd
    )


def reservation_cost(input_tokens: int, max_output_tokens: int, model: str) -> Decimal:
    rates = MODEL_RATES[model]
    tokens = nonnegative_integer(input_tokens)
    if not 1 <= nonnegative_integer(max_output_tokens) <= MAX_OUTPUT_TOKENS:
        raise CaseError("Invalid model output limit")
    if tokens > 272000:
        raise CaseError("This baseline uses the short-context Standard rates")
    # Reserve at the cache-write rate even when a cache write is not expected.
    return (
        tokens * Decimal(rates["cache_write_30m"])
        + max_output_tokens * Decimal(rates["output"])
    ) / MILLION


def reserve(
    input_tokens: int,
    budget: Decimal,
    *,
    max_output_tokens: int = MAX_OUTPUT_TOKENS,
    model: str = MODEL,
) -> Decimal:
    upper = reservation_cost(input_tokens, max_output_tokens, model)
    if not budget.is_finite() or budget <= 0:
        raise CaseError("The USD budget must be a positive finite amount")
    if upper > budget:
        raise BudgetExhausted(
            f"Required reservation USD {upper:f} exceeds budget USD {budget:f}"
        )
    return upper


def usage_cost(body: dict, *, expected_model: str = MODEL) -> Decimal:
    if body.get("service_tier") != "default":
        raise CaseError("The provider did not confirm Standard service")
    model = body.get("model", "")
    rates = MODEL_RATES[expected_model]
    if not isinstance(model, str) or not re.fullmatch(
        re.escape(expected_model) + r"(?:-\d{4}-\d{2}-\d{2})?", model
    ):
        raise CaseError(
            f"The provider did not return the requested model {expected_model}"
        )
    usage = body.get("usage")
    if not isinstance(usage, dict):
        raise CaseError("Missing provider usage")
    input_tokens = nonnegative_integer(usage.get("input_tokens"))
    output_tokens = nonnegative_integer(usage.get("output_tokens"))
    details = usage.get("input_tokens_details")
    if not isinstance(details, dict):
        raise CaseError("Missing provider input-token breakdown")
    cached = nonnegative_integer(details.get("cached_tokens", 0))
    writes = nonnegative_integer(details.get("cache_write_tokens", 0))
    cache_detail = details.get("cache_write_tokens_details")
    if cache_detail is not None and (
        not isinstance(cache_detail, dict)
        or nonnegative_integer(cache_detail.get("ttl_12h_tokens", 0)) != 0
        or nonnegative_integer(cache_detail.get("ttl_30m_tokens", 0)) != writes
    ):
        raise CaseError(
            "The provider cache-write breakdown differs from the requested 30-minute policy"
        )
    if (
        "total_tokens" in usage
        and nonnegative_integer(usage["total_tokens"]) != input_tokens + output_tokens
    ):
        raise CaseError("Provider token totals do not reconcile")
    if cached + writes > input_tokens or input_tokens > 272000:
        raise CaseError(
            "Provider usage cannot be priced under the baseline's Standard rates"
        )
    return (
        (input_tokens - cached - writes) * Decimal(rates["ordinary_input"])
        + cached * Decimal(rates["cached_input"])
        + writes * Decimal(rates["cache_write_30m"])
        + output_tokens * Decimal(rates["output"])
    ) / MILLION


def request_record(stage, payload, input_tokens, budget_remaining) -> dict:
    limit = payload["max_output_tokens"]
    reservation = reserve(
        input_tokens, budget_remaining, max_output_tokens=limit, model=payload["model"]
    )
    return {
        "stage": stage,
        "request_sha256": fingerprint(json_bytes(payload)),
        "max_output_tokens": limit,
        "input_tokens_preflight": input_tokens,
        "reservation_usd": format(reservation, "f"),
    }


REVIEW_MIN_OUTPUT = 900
RECOVERY_POLICY = "localized-patch-linked-outlook-full-review-v5"


def funded_limit(stage, model, input_tokens, available, desired, *, ticket=None):
    # Size only the bounded replacement of an adaptive call. The receipt
    # retains its distinct stage and request fingerprint for offline replay.
    replacement = (
        stage.endswith(".format")
        and ticket is not None
        and ticket.get("arm") == "adaptive"
        and not ticket.get("policy")
    )
    if replacement:
        stage = stage.removesuffix(".format")
    if stage not in (
        "lead.memo",
        "lead.memo_repair",
        "lead.revise",
        "review.initial",
        "review.recheck",
        "forecast.analyze",
        "forecast.repair",
        "dispute.adjudicate",
    ):
        return desired
    rates = MODEL_RATES[model]
    affordable = int(
        (available * MILLION - input_tokens * Decimal(rates["cache_write_30m"]))
        / Decimal(rates["output"])
    )
    # Leave archived assignments on their registered funding policy. For current
    # adaptive recovery, a smaller grant could buy an unusable partial review.
    recovery = (
        stage == "review.recheck"
        and ticket is not None
        and ticket.get("arm") == "adaptive"
        and ticket.get("policy") == RECOVERY_POLICY
    )
    minimum = (
        REVIEW_MIN_OUTPUT
        if recovery or (replacement and stage.startswith("review."))
        else 768
    )
    if recovery and desired < minimum:
        raise CaseError("Recovery review request below its minimum")
    return min(desired, affordable) if affordable >= min(minimum, desired) else desired


class Meter(FrozenMeter):
    def __init__(
        self,
        directory: Path,
        record: dict,
        provider: OpenAIResponses,
        *,
        continuing=False,
        pause=None,
    ):
        self.directory = directory
        self.record = record
        self.provider = provider
        self.budget = Decimal(record["budget_usd"])
        self.pause = pause
        self.seen = set()
        self.ids = {}
        self.lock = Lock()
        self.stopped = False
        self.start = perf_counter()
        if continuing:
            self.spent, self.pending = verify_ledger(record, partial=True)
            last_event_ms = (
                event_time(record, *record["events"][-1]) if record["events"] else 0
            )
            self.offset_ms = max(record.get("elapsed_ms", 0), last_event_ms)
        else:
            self.spent, self.pending, self.offset_ms = Decimal(0), {}, 0
            self.record.update(calls={}, events=[])
            self.save()

    def restore(self):
        """Replay V2 charges, allowing only explicitly discarded, receipted output limits."""
        ticket = self.record.get("ticket", {})
        if ticket.get("arm") != "adaptive" or ticket.get("policy"):
            return super().restore()
        calls = self.record["calls"]
        ids_path = self.directory / "provider-ids.json"
        self.ids = load(ids_path) if ids_path.exists() else {}
        journal = self.directory / "receipts"
        expected = {receipt_path(self.directory, s) for s in calls}
        if (
            set(self.ids) - calls.keys()
            or journal.is_symlink()
            or set(journal.glob("*.json")) - expected
        ):
            raise CaseError("Unexpected private receipt or provider identifier")
        recovered = []
        for stage, call in calls.items():
            path = receipt_path(self.directory, stage)
            if not path.exists():
                if stage in self.pending:
                    continue
                raise CaseError(f"Missing private provider receipt for {stage}")
            receipt = load_receipt(path)
            if (
                receipt["checkpoint_id"] != self.record.get("checkpoint_id")
                or receipt["stage"] != stage
                or receipt["request_sha256"] != call["request_sha256"]
                or fingerprint(json_bytes(receipt["ids"]))
                != receipt["provider"]["ids_sha256"]
                or (stage in self.ids and self.ids[stage] != receipt["ids"])
            ):
                raise CaseError(f"Private receipt does not match {stage}")
            if stage in self.pending:
                self.settle(stage, receipt)
                recovered.append(stage)
            if (
                call.get("receipt_sha256") != fingerprint(json_bytes(receipt))
                or call["provider"] != receipt["provider"]
                or call.get("output") != receipt.get("output")
                or (truncated(call) and not verified_limit(call, receipt))
            ):
                raise CaseError(f"Saved output or receipt changed for {stage}")
            if not truncated(call) and (
                "output" not in call or call["provider"]["status"] != "completed"
            ):
                raise CaseError(
                    f"{stage} was billed without usable output; its charge is retained"
                )
            self.ids[stage] = receipt["ids"]
        if self.pending:
            self.record["state"] = "needs_reconciliation"
            self.save()
            raise CaseError(
                "Unconfirmed provider dispatch; its charge remains reserved"
            )
        if self.ids:
            publish(ids_path, json_bytes(self.ids))
        return recovered

    def settle(self, stage, receipt):
        call = self.record["calls"][stage]
        provider = receipt["provider"]
        self.ids[stage] = receipt["ids"]
        publish(self.directory / "provider-ids.json", json_bytes(self.ids))
        self.offset_ms += max(0, receipt["received_ms"] - self.elapsed())
        call.update(
            provider=provider,
            confirmed_ms=self.elapsed(),
            receipt_sha256=fingerprint(json_bytes(receipt)),
        )
        cost = usage_cost(provider, expected_model=call["model"])
        self.spent += cost
        del self.pending[stage]
        self.record["events"].append(["settle", stage])
        call["estimated_model_cost_usd"] = format(cost, "f")
        try:
            check_usage(call, cost)
            if "output_error" in receipt:
                ticket = self.record.get("ticket", {})
                if (
                    ticket.get("arm") == "adaptive"
                    and not ticket.get("policy")
                    and not stage.endswith(".format")
                    and verified_limit(
                        {**call, "discarded": "max_output_tokens"}, receipt
                    )
                ):
                    call["discarded"] = "max_output_tokens"
                    return
                raise CaseError(receipt["output_error"])
            if _conflicted(provider) or provider.get("status") != "completed":
                raise CaseError("Conflicting provider completion")
            call["output"] = receipt["output"]
        finally:
            self.save()

    def __call__(
        self, stage: str, prompt: dict, limit: int, *, keep_usd: Decimal | None = None
    ):
        model = prompt["model"]
        with self.lock:
            self.check_dispatch()
            if stage in self.seen:
                raise CaseError(f"Duplicate assignment {stage} cannot dispatch")
            skips = self.record.get("skipped_calls", {})
            if stage in self.record["calls"] or stage in skips:
                if keep_usd is not None:
                    check_decision_order(self.record, stage, self.seen)
                self.seen.add(stage)
                entry = skips[stage] if stage in skips else self.record["calls"][stage]
                return recorded_output(entry, stage, prompt, limit, keep_usd)
            self.seen.add(stage)
            if self.provider is None:
                self.provider = OpenAIResponses(
                    project_key(PROJECT_ROOT / ".env.local")
                )
        if model == ASTRA_63:
            prompt = review_request(stage, prompt)
        tokens = self.provider.count(prompt)
        with self.lock:
            self.check_dispatch()
            available = self.budget - self.spent - sum(self.pending.values())
            if keep_usd is not None:
                if not keep_usd.is_finite() or keep_usd < 0:
                    raise CaseError("Invalid protected review allowance")
                available -= keep_usd
            granted = funded_limit(
                stage, model, tokens, available, limit, ticket=self.record.get("ticket")
            )
            payload = generation_request(prompt, max_output_tokens=granted)
            if (
                keep_usd is not None
                and reservation_cost(tokens, granted, model) > available
            ):
                self.record.setdefault("skipped_calls", {})[stage] = {
                    "stage": stage,
                    "model": model,
                    "input_tokens_preflight": tokens,
                    "max_output_tokens": granted,
                    "requested_output_tokens": limit,
                    "request_sha256": fingerprint(json_bytes(payload)),
                    "protected_usd": str(keep_usd),
                    "checked_ms": self.elapsed(),
                }
                self.record["events"].append(["skip", stage])
                self.save()
                return None
            if available <= 0:
                raise BudgetExhausted(
                    "The assignment has no unreserved funds available"
                )
            call = request_record(stage, payload, tokens, available)
            if keep_usd is not None:
                call["protected_usd"] = str(keep_usd)
            if limit != granted:
                call["requested_output_tokens"] = limit
            self.pending[stage] = Decimal(call["reservation_usd"])
            self.record["calls"][stage] = call
            self.record["events"].append(["reserve", stage])
            call.update(model=model, dispatched_ms=self.elapsed())
            self.save()
        try:
            response = self.provider.generate(payload)
            with self.lock:
                receipt = provider_receipt(
                    self.record,
                    stage,
                    call,
                    response,
                    "tools" in prompt,
                    self.elapsed(),
                )
                save_receipt(self.directory, receipt)
                self.settle(stage, receipt)
                if self.pause is not None and self.pause.is_set():
                    raise PauseRequested
                return TRUNCATED if truncated(call) else call["output"]
        except Exception:
            with self.lock:
                self.stopped = True
                self.save()
            raise


def verify_ledger(record: dict, *, partial=False):
    budget = Decimal(record["budget_usd"])
    if not budget.is_finite() or budget <= 0:
        raise CaseError("Invalid run budget")
    spent = Decimal(0)
    pending = {}
    dispatched = set()
    skipped = set()
    last_ms = 0
    for event, stage in record["events"]:
        entries = (
            record.get("skipped_calls", {}) if event == "skip" else record["calls"]
        )
        if stage not in entries:
            raise CaseError("Ledger event has no provider call")
        call = entries[stage]
        model = call["model"]
        if model not in MODEL_RATES or call["stage"] != stage:
            raise CaseError("Invalid route or model in the ledger")
        if event in ("reserve", "skip") and stage not in dispatched | skipped:
            protected = Decimal(call.get("protected_usd", "0"))
            if not protected.is_finite() or protected < 0:
                raise CaseError("Invalid protected review allowance")
            available = budget - spent - sum(pending.values()) - protected
            requested = call.get("requested_output_tokens", call["max_output_tokens"])
            granted = funded_limit(
                stage,
                model,
                call["input_tokens_preflight"],
                available,
                requested,
                ticket=record.get("ticket"),
            )
            if granted != call["max_output_tokens"]:
                raise CaseError(
                    "The output allowance differs from the remaining budget"
                )
            amount = reservation_cost(call["input_tokens_preflight"], granted, model)
            if event == "skip":
                if "protected_usd" not in call or amount <= available:
                    raise CaseError("Skipped assignment was affordable")
                skipped.add(stage)
            else:
                if amount > available or amount != Decimal(call["reservation_usd"]):
                    raise CaseError(
                        "Saved reservation differs from the applicable model rates or budget"
                    )
                pending[stage] = amount
                dispatched.add(stage)
        elif event == "settle" and stage in pending:
            cost = usage_cost(call["provider"], expected_model=model)
            check_usage(call, cost)
            if (
                _conflicted(call["provider"])
                and (not partial or "output" in call)
                or "output" in call
                and call["provider"]["status"] != "completed"
            ):
                raise CaseError(
                    "Conflicting provider output cannot support a completion"
                )
            if "discarded" in call and (
                not truncated(call)
                or record.get("ticket", {}).get("arm") != "adaptive"
                or record["ticket"].get("policy")
                or stage.endswith(".format")
                or call["model"] != stage_model(stage, "adaptive")
            ):
                raise CaseError("Invalid discarded generation")
            if cost != Decimal(call["estimated_model_cost_usd"]) or (
                not partial
                and call["provider"]["status"] != "completed"
                and not (
                    truncated(call)
                    and (
                        stage
                        in {
                            "forecast.analyze",
                            "lead.memo_repair",
                            "research.supplement",
                        }
                        or stage + ".format" in record["calls"]
                    )
                )
            ):
                raise CaseError(
                    "Provider receipt does not support the saved cost or completion"
                )
            spent += cost
            del pending[stage]
        else:
            raise CaseError("Out-of-order or duplicate spend event")
        stamp = event_time(record, event, stage)
        if (
            type(stamp) is not int
            or stamp < last_ms
            or stamp > record.get("elapsed_ms", stamp)
        ):
            raise CaseError("Provider event timing does not agree with the run clock")
        if event == "settle":
            duration = call["provider"]["elapsed_ms"]
            if (
                type(duration) is not int
                or not 0 <= duration <= stamp - call["dispatched_ms"] + 2
            ):
                raise CaseError("Provider latency exceeds the measured call interval")
        last_ms = stamp
    if (
        (pending and not partial)
        or dispatched != set(record["calls"])
        or skipped != set(record.get("skipped_calls", {}))
        or spent != Decimal(record["estimated_model_cost_usd"])
        or Decimal(record["unreconciled_reservation_usd"]) != sum(pending.values())
    ):
        raise CaseError("The saved ledger does not reconcile")
    return spent, pending
