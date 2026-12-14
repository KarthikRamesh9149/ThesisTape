"""Private request lookup for support. A lookup cannot confirm usage or release funds."""

import json
import re
from contextvars import ContextVar
from datetime import UTC, datetime
from http.client import HTTPException
from time import perf_counter
from urllib.error import HTTPError
from urllib.request import Request, build_opener
from uuid import uuid4

from scripts.disney_hulu_case import CaseError
from scripts.run_checkpoint import publish
from scripts.sol_baseline import fingerprint, json_bytes
from scripts.sol_provider import OPENAI_URL, NoRedirect, OpenAIResponses, Result

from .model_meter import Meter as OriginalMeter
from .model_meter import stage_model

# Sharing a transport across concurrent stages must not mix up identical requests.
_assignment = ContextVar("v2_meter_assignment", default=None)


class Meter(OriginalMeter):
    """Keep the original cost, checkpoint and restart rules for every V2 stage."""

    def __init__(self, directory, record, provider, *, continuing=False, pause=None):
        super().__init__(
            directory, record, provider, continuing=continuing, pause=pause
        )
        self._awaiting_receipts = continuing or bool(self.pending)

    def restore(self):
        # A caught verification failure must not allow a different stage to run.
        self._awaiting_receipts = True
        recovered = super().restore()
        self._awaiting_receipts = False
        return recovered

    def check_dispatch(self):
        if self._awaiting_receipts:
            raise CaseError("Reconcile saved generation receipts before continuing")
        super().check_dispatch()

    def __call__(self, stage, prompt, limit, *, keep_usd=None):
        if self.record.get("ticket", {}).get("arm") == "adaptive" and prompt[
            "model"
        ] != stage_model(stage, "adaptive"):
            raise CaseError("Model does not match the adaptive research role")
        token = _assignment.set((self, stage))
        try:
            return super().__call__(stage, prompt, limit, keep_usd=keep_usd)
        finally:
            _assignment.reset(token)


class DispatchTrace:
    """One lookup per reserved stage, separate from the financial receipt journal."""

    def __init__(self, directory, record, call):
        stage = call["stage"]
        self.path = directory / f"provider-request-{fingerprint(stage.encode())}.json"
        self.entry = {
            "checkpoint_id": record.get("checkpoint_id"),
            "stage": stage,
            "request_sha256": call["request_sha256"],
        }

    def prepare(self, payload):
        """Persist a new ID before the transport can send any bytes."""
        if (
            "client_request_id" in self.entry
            or self.path.is_symlink()
            or self.path.exists()
            or not self.entry["checkpoint_id"]
            or fingerprint(json_bytes(payload)) != self.entry["request_sha256"]
        ):
            raise CaseError("Duplicate or mismatched generation request")
        self.entry.update(
            client_request_id=str(uuid4()), prepared_utc=datetime.now(UTC).isoformat()
        )
        publish(self.path, json_bytes(self.entry))
        return self.entry["client_request_id"]

    def unconfirmed(self, headers, status=None):
        """Keep only a bounded request ID and HTTP status. Never copy the body."""
        if status is not None:
            self.entry["http_status"] = status
        request_id = next(
            (v for k, v in (headers or {}).items() if k.lower() == "x-request-id"), None
        )
        if isinstance(request_id, str) and re.fullmatch(
            r"req[_-][A-Za-z0-9_-]{1,192}", request_id
        ):
            self.entry["request_id"] = request_id
        publish(self.path, json_bytes(self.entry))


class MeteredResponses(OpenAIResponses):
    """V2 generation only. The registered V1 transport remains byte-for-byte frozen."""

    def generate(self, payload):
        active = _assignment.get()
        if active is None:
            raise CaseError("A V2 generation requires a metered assignment")
        meter, stage = active
        with meter.lock:
            if stage not in meter.pending:
                raise CaseError("Missing V2 generation reservation")
            trace = DispatchTrace(
                meter.directory, meter.record, meter.record["calls"][stage]
            )
            client_id = trace.prepare(payload)
        request = Request(
            f"{OPENAI_URL}/responses",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._key}",
                "Content-Type": "application/json",
                "X-Client-Request-Id": client_id,
            },
            method="POST",
        )
        start = perf_counter()
        headers = None
        try:
            with build_opener(NoRedirect()).open(request, timeout=120) as response:
                headers = response.headers
                body = json.load(response)
        except HTTPError as error:
            trace.unconfirmed(error.headers, error.code)
            # Provider messages and parameter values may include the original input.
            try:
                with error:
                    code = json.loads(error.read(8192)).get("error", {}).get("code")
            except (AttributeError, ValueError, HTTPException, OSError):
                code = None
            suffix = (
                f" ({code})"
                if code
                in (
                    "invalid_prompt",
                    "rate_limit_exceeded",
                    "insufficient_quota",
                    "context_length_exceeded",
                    "invalid_request_error",
                    "server_error",
                )
                else ""
            )
            raise CaseError(
                f"OpenAI responses returned HTTP {error.code}{suffix}"
            ) from None
        except (HTTPException, OSError):
            if headers is not None:
                trace.unconfirmed(headers)
            raise CaseError(
                "OpenAI responses did not return a confirmed response"
            ) from None
        except ValueError:
            trace.unconfirmed(headers)
            raise CaseError(
                "OpenAI responses returned an invalid JSON response"
            ) from None
        if not isinstance(body, dict):
            trace.unconfirmed(headers)
            raise CaseError("OpenAI responses returned an unexpected response")
        return Result(
            body, headers.get("x-request-id"), round((perf_counter() - start) * 1000)
        )
