"""Exercise the 400-question launcher's funding decision without constructing a provider."""

import argparse
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.sol_baseline import json_bytes

from .. import batch, pilot, test_spend
from ..__main__ import offline


class FundingAccepted(Exception):
    """Stop at the exact point where the funded launcher would construct its provider."""


def stop_before_provider():
    raise FundingAccepted


def check(questions, pool, credits, approval, settled, outstanding):
    case_cap = Decimal("0.25")
    policy = {
        "pool_usd": pool,
        "unstarted_floor_usd": Decimal("0.15"),
        "recover_withheld": True,
    }
    plan = batch.prepare(questions, "team", case_cap, **policy)
    # Give this hypothetical project exactly enough lifetime headroom so this check
    # measures the credit and authorization limits independently of any real account.
    minimum_cap = (settled + outstanding + pilot.RESERVE + pool).quantize(
        Decimal("0.01"), rounding=ROUND_CEILING
    )
    with TemporaryDirectory() as temp:
        root = Path(temp) / "batch"
        try:
            batch.funded_run(
                questions,
                "team",
                case_cap,
                plan["registration"],
                minimum_cap,
                credits,
                approval,
                stop_before_provider,
                root=root,
                prior_exposure=lambda: (settled, outstanding),
                **policy,
            )
        except FundingAccepted:
            accepted = True
        except ValueError as exc:
            if (
                str(exc)
                != "Insufficient confirmed funding for every remaining assignment"
            ):
                raise
            accepted = False
        else:
            raise RuntimeError("Expected the launcher to stop before dispatch")
        if (root / "started.json").exists():
            raise RuntimeError("Budget rehearsal attempted to start a question")
    credit_headroom = credits - outstanding - pilot.RESERVE
    if accepted != (pool <= min(approval, credit_headroom)):
        raise ValueError(
            "Launcher decision disagrees with the credit and authorization limits"
        )
    return {
        "pool_usd": str(pool),
        "registration": plan["registration"],
        "registered_questions": len(plan["assignments"]),
        "scenario_credits_usd": str(credits),
        "scenario_run_authorization_usd": str(approval),
        "hypothetical_minimum_lifetime_cap_rounded_up_usd": str(minimum_cap),
        "credit_room_after_reserve_and_outstanding_usd": str(credit_headroom),
        "launcher_would_accept": accepted,
    }


def rehearse(questions):
    settled, outstanding = batch._prior_exposure()
    campaign = test_spend.report(require_terminal=True)
    remaining = (
        test_spend.TEST_LIMIT
        - Decimal(campaign["settled_estimate_usd"])
        - Decimal(campaign["outstanding_usd"])
    )
    future = Decimal(75)
    trial = Decimal(2)
    original, shared = Decimal(70), Decimal("67.50")
    return {
        "method": "Real fresh-batch funding path for all 400 public questions. Outbound sockets disabled. Each scenario has its own temporary journal and stops before provider construction. Future balances and lifetime ceilings are planning assumptions.",
        "provider_calls": 0,
        "registered_contingency_usd": str(pilot.RESERVE),
        "project_settled_estimate_usd": str(settled),
        "older_and_current_outstanding_usd": str(outstanding),
        "remaining_test_allowance_usd": str(remaining),
        "scenarios": {
            "current_test_allowance_only": check(
                questions, shared, remaining, Decimal(0), settled, outstanding
            ),
            "future_75_before_another_test": check(
                questions, original, future, original, settled, outstanding
            ),
            "future_75_after_2_test_original_pool": check(
                questions,
                original,
                future - trial,
                original,
                settled + trial,
                outstanding,
            ),
            "future_75_after_2_test_smaller_pool": check(
                questions, shared, future - trial, shared, settled + trial, outstanding
            ),
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("questions", type=Path)
    args = parser.parse_args()
    offline()
    print(json_bytes(rehearse(args.questions)).decode(), end="")
