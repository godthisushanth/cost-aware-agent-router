"""Cost-of-error policy: pick the tier minimizing expected *total* cost.

    expected_total_cost(tier) = inference_cost(tier) * pacing_multiplier
                                 + P(wrong | category, tier) * cost_of_error(category)

This is the core economic difference from a plain cost/quality router: two
requests that look equally "easy" to a semantic classifier can have wildly
different expected_total_cost if being wrong on one of them is far more
expensive downstream (a billing dispute vs. a FAQ). P(wrong) comes from
`ledger.p_wrong`, learned from historical outcomes (Laplace-smoothed toward
each tier's prior error rate when data is sparse).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

from app.ledger import Ledger
from app.policies.base import RoutingState
from app.schemas import RequestContext, TierConfig

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
CATEGORIES_PATH = DATA_DIR / "cost_of_error_categories.yaml"


@lru_cache(maxsize=1)
def _load_categories(path: Path = CATEGORIES_PATH) -> tuple[dict[str, float], float]:
    raw = yaml.safe_load(path.read_text())
    return raw["categories"], raw["default_cost_of_error"]


def cost_of_error_for(category: str) -> float:
    categories, default = _load_categories()
    return categories.get(category, default)


def _inference_cost(tier: TierConfig, ctx: RequestContext) -> float:
    return (
        (ctx.est_input_tokens / 1000) * tier.cost_per_1k_input
        + (ctx.est_output_tokens / 1000) * tier.cost_per_1k_output
    )


def apply(state: RoutingState, ctx: RequestContext, ledger: Ledger) -> tuple[TierConfig, float, float]:
    """Returns (chosen_tier, real_inference_cost, expected_total_cost_used_for_decision)."""

    if state.forced_tier is not None:
        tier = state.forced_tier
        real_cost = _inference_cost(tier, ctx)
        state.log(f"budget hard guard already forced tier '{tier.name}' -- skipping cost-of-error minimization")
        return tier, real_cost, real_cost

    base_cost_of_error = cost_of_error_for(ctx.intent_category) * state.cost_of_error_multiplier

    scored = []
    for tier in state.eligible_tiers:
        real_cost = _inference_cost(tier, ctx)
        adjusted_cost = real_cost * state.pacing_multiplier
        p_wrong = ledger.p_wrong(ctx.intent_category, tier.name, tier.assumed_error_rate)
        expected_total = adjusted_cost + p_wrong * base_cost_of_error
        scored.append((tier, real_cost, expected_total, p_wrong))
        state.log(
            f"  candidate '{tier.name}': inference=${real_cost:.4f} (x{state.pacing_multiplier:.2f} "
            f"pacing = ${adjusted_cost:.4f}), P(wrong)={p_wrong:.3f}, "
            f"cost_of_error=${base_cost_of_error:.2f} -> expected_total=${expected_total:.4f}"
        )

    chosen_tier, real_cost, expected_total, p_wrong = min(scored, key=lambda s: s[2])
    state.log(
        f"chosen '{chosen_tier.name}' minimizing expected_total_cost (${expected_total:.4f})"
    )
    return chosen_tier, real_cost, expected_total
