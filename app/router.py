"""RouterEngine: composes the three policy layers into one routing decision.

Order: connectivity/urgency (eligibility + error-cost boost) -> budget pacing
(cost multiplier + hard guard) -> cost-of-error (final tier selection). Each
step appends to a shared trace so a RoutingDecision is fully explainable, not
a black box.
"""

from __future__ import annotations

import time

from app.ledger import Ledger
from app.policies import budget_pacing, connectivity_urgency, cost_of_error
from app.policies.base import RoutingState
from app.registry import TierRegistry
from app.schemas import RequestContext, RoutingDecision

DEFAULT_DAILY_BUDGET = 5.0


class RouterEngine:
    def __init__(
        self,
        registry: TierRegistry | None = None,
        ledger: Ledger | None = None,
        budgets: dict[str, float] | None = None,
        default_daily_budget: float = DEFAULT_DAILY_BUDGET,
    ):
        self.registry = registry or TierRegistry()
        self.ledger = ledger or Ledger()
        self.budgets = budgets or {}
        self.default_daily_budget = default_daily_budget

    def daily_budget_for(self, budget_id: str) -> float:
        return self.budgets.get(budget_id, self.default_daily_budget)

    def route(self, ctx: RequestContext, now: float | None = None, record_spend: bool = True) -> RoutingDecision:
        now = now if now is not None else time.time()
        state = RoutingState(eligible_tiers=self.registry.all())

        connectivity_urgency.apply(state, ctx, self.registry, self.ledger)
        budget_pacing.apply(state, ctx, self.ledger, self.daily_budget_for(ctx.budget_id), now=now)
        chosen_tier, real_cost, expected_total = cost_of_error.apply(state, ctx, self.ledger)

        if record_spend:
            self.ledger.record_spend(ctx.budget_id, real_cost, chosen_tier.name, ts=now)

        return RoutingDecision(
            chosen_tier=chosen_tier.name,
            expected_inference_cost=real_cost,
            expected_total_cost=expected_total,
            pacing_ratio=state.pacing_ratio,
            pacing_multiplier=state.pacing_multiplier,
            trace=state.trace,
        )
