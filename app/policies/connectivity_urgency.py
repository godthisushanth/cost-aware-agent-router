"""Connectivity + urgency policy.

Two responsibilities:
  1. Filter eligible tiers by real-time network status -- offline requests
     physically cannot reach a cloud tier, so this isn't a soft preference.
  2. When a category has little/no historical outcome data yet, boost the
     assumed cost-of-error by an urgency multiplier. Rationale: with no data,
     the cost_of_error policy would otherwise treat an untested "high
     urgency" request the same as a routine one -- that's the wrong default
     for e.g. a clinical-urgent note vs. a routine one, so urgency stands in
     as a prior until real outcome data accumulates.
"""

from __future__ import annotations

from app.ledger import Ledger
from app.policies.base import RoutingState
from app.registry import TierRegistry
from app.schemas import RequestContext

# Below this many recorded outcomes for a category (across all tiers), we
# treat cost-of-error as "unknown" and lean on the urgency prior instead.
MIN_HISTORY_FOR_CONFIDENCE = 5

URGENCY_MULTIPLIER = {"low": 1.0, "medium": 2.0, "high": 5.0}


def _outcome_count_for_category(ledger: Ledger, category: str, tiers: list) -> int:
    # Reuses p_wrong's underlying table via a direct count query would need a
    # new ledger method; simplest correct approach: sum smoothed-vs-raw isn't
    # needed here, just whether *any* real data exists. Ledger exposes only
    # p_wrong, so we approximate via a tiny dedicated query on the same table.
    return ledger.count_outcomes_for_category(category)


def apply(state: RoutingState, ctx: RequestContext, registry: TierRegistry, ledger: Ledger) -> RoutingState:
    # -- 1. connectivity eligibility -----------------------------------------
    if ctx.network_status == "offline":
        eligible = registry.local_tiers()
        state.log(
            f"network_status=offline -> eligible tiers restricted to local-only: "
            f"{[t.name for t in eligible]}"
        )
    elif ctx.network_status == "degraded":
        eligible = list(registry.local_tiers())
        cheapest_cloud = registry.cheapest_cloud_tier()
        if cheapest_cloud and cheapest_cloud not in eligible:
            eligible.append(cheapest_cloud)
        state.log(
            f"network_status=degraded -> eligible tiers restricted to local + cheapest cloud: "
            f"{[t.name for t in eligible]}"
        )
    else:
        eligible = registry.all()
        state.log(f"network_status=online -> all tiers eligible: {[t.name for t in eligible]}")

    if not eligible:
        # Misconfiguration guard: no local tier exists and we're offline/degraded.
        eligible = [registry.cheapest_tier()]
        state.log(
            "no tiers matched connectivity constraints -- falling back to the "
            f"cheapest configured tier as a last resort: {eligible[0].name}"
        )

    state.eligible_tiers = eligible

    # -- 2. urgency-driven cost-of-error boost -------------------------------
    history_count = _outcome_count_for_category(ledger, ctx.intent_category, eligible)
    if history_count < MIN_HISTORY_FOR_CONFIDENCE:
        multiplier = URGENCY_MULTIPLIER[ctx.urgency]
        state.cost_of_error_multiplier = multiplier
        state.log(
            f"only {history_count} historical outcomes for category='{ctx.intent_category}' "
            f"(< {MIN_HISTORY_FOR_CONFIDENCE}) -> leaning on urgency='{ctx.urgency}' prior, "
            f"cost_of_error multiplier={multiplier}x"
        )
    else:
        state.cost_of_error_multiplier = 1.0
        state.log(
            f"{history_count} historical outcomes for category='{ctx.intent_category}' "
            f"-> using learned P(wrong) directly, no urgency boost"
        )

    return state
