"""Protect the primary independent review before its provider generation is dispatched."""

from scripts.sol_baseline import PROJECT_ROOT
from scripts.sol_provider import project_key
from scripts.team_meter import Meter

from .dispatch_trace import MeteredResponses
from .model_meter import REVIEW_MIN_OUTPUT, reserve

# The shortest of 47 confirmed usable reviews consumed 958 output tokens.
# A separately metered 776-token review ended incomplete. This floor is an
# admission threshold; the normal request still allows up to 2,700.
MIN_OUTPUT = REVIEW_MIN_OUTPUT


class ReviewBudget:
    def __init__(self, meter):
        self.meter = meter
        self.transport = meter.provider

    def _transport(self):
        if self.transport is None:
            self.transport = MeteredResponses(project_key(PROJECT_ROOT / ".env.local"))
        return self.transport

    def count(self, prompt):
        tokens = self._transport().count(prompt)
        if prompt.get("text", {}).get("format", {}).get("name") == "Review":
            with self.meter.lock:
                available = (
                    self.meter.budget
                    - self.meter.spent
                    - sum(self.meter.pending.values())
                )
                reserve(
                    tokens,
                    available,
                    max_output_tokens=MIN_OUTPUT,
                    model=prompt["model"],
                )
        return tokens

    def generate(self, payload):
        return self._transport().generate(payload)


def protect(ask):
    # Each production research assignment runs its stages sequentially on one meter.
    # Offline replay supplies a recorded callable and never constructs a transport.
    if isinstance(ask, Meter) and not isinstance(ask.provider, ReviewBudget):
        ask.provider = ReviewBudget(ask)
