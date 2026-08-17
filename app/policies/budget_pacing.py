"""Budget pacing policy, borrowed from real-time ad bidding.

Ad exchanges don't just cap spend at a hard budget -- they pace delivery
against a target curve over the period so the budget doesn't exhaust by
midday and go dark for the rest of it, and so slack early in the period gets
used rather than wasted. This applies the same idea to LLM/agent spend:

  - Compute an "ideal" cumulative spend curve (linear over the period, by
    default) and compare it to actual spend so far -> pacing_ratio.
  - Underspending (ratio well below 1) relaxes the effective cost of
    every tier, so the cost-of-error policy is freer to pick a premium tier.
  - Overspending (ratio at or above 1) inflates the effective cost of every
    tier proportionally to how far ahead of pace we are, biasing the
    cost-of-error policy toward cheaper tiers -- soft pressure, not a cutoff.
  - A hard guard below that: if the period's budget is already exhausted,
    force the cheapest eligible tier no matter what the cost-of-error policy
    would otherwise pick. This takes priority over error-risk minimization
    by design -- see README limitations.
"""

from __future__ import annotations

import time

from app.ledger import Ledger
from app.policies.base import RoutingState
from app.schemas import RequestContext

# Pacing band: within [UNDERSPEND_THRESHOLD, 1.0) we're close enough to the
# ideal curve that no adjustment is applied.
UNDERSPEND_THRESHOLD = 0.8
OVERSPEND_GAIN = 2.0  # how aggressively the multiplier grows once overspending
MAX_MULTIPLIER = 5.0
MIN_MULTIPLIER = 0.5
EPSILON = 1e-6


def day_period(now: float) -> tuple[float, float]:
    """UTC midnight-to-midnight period containing `now`."""
    start_of_day = now - (now % 86400)
    return start_of_day, start_of_day + 86400


def _pacing_multiplier(pacing_ratio: float) -> float:
    if pacing_ratio <= UNDERSPEND_THRESHOLD:
        # Underspending: relax down to MIN_MULTIPLIER as ratio approaches 0.
        return max(MIN_MULTIPLIER, 1 - (UNDERSPEND_THRESHOLD - pacing_ratio))
    if pacing_ratio >= 1.0:
        # Overspending: grow past 1x proportionally to how far ahead of pace.
        return min(MAX_MULTIPLIER, 1 + (pacing_ratio - 1) * OVERSPEND_GAIN)
    return 1.0  # normal pace band, no adjustment


def apply(
    state: RoutingState,
    ctx: RequestContext,
    ledger: Ledger,
    daily_budget: float,
    now: float | None = None,
) -> RoutingState:
    now = now if now is not None else time.time()
    period_start, period_end = day_period(now)

    elapsed_fraction = min(1.0, max(0.0, (now - period_start) / (period_end - period_start)))
    ideal_spend = daily_budget * elapsed_fraction
    actual_spend = ledger.spend_in_period(ctx.budget_id, period_start, period_end)

    pacing_ratio = actual_spend / max(ideal_spend, daily_budget * 0.01 + EPSILON)
    multiplier = _pacing_multiplier(pacing_ratio)

    state.pacing_ratio = pacing_ratio
    state.pacing_multiplier = multiplier
    state.log(
        f"budget_id='{ctx.budget_id}': spent ${actual_spend:.4f} of an ideal "
        f"${ideal_spend:.4f} at this point in the day (daily budget ${daily_budget:.2f}) "
        f"-> pacing_ratio={pacing_ratio:.2f}, cost multiplier={multiplier:.2f}x"
    )

    remaining = daily_budget - actual_spend
    if remaining <= 0:
        cheapest = min(
            state.eligible_tiers,
            key=lambda t: t.cost_per_1k_input + t.cost_per_1k_output,
        )
        state.forced_tier = cheapest
        state.log(
            f"daily budget exhausted (${actual_spend:.4f} >= ${daily_budget:.2f}) -> "
            f"hard guard forces cheapest eligible tier '{cheapest.name}', "
            "overriding cost-of-error minimization"
        )

    return state
