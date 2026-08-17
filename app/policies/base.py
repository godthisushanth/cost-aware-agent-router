"""Shared state threaded through the policy chain.

Each policy module exposes an `apply(state, ctx, ...)` function that mutates
and returns a `RoutingState`. Order matters -- see router.py:
connectivity/urgency (filters eligible tiers, sets the error-cost boost) runs
first, then budget pacing (sets the cost multiplier, and can force a tier via
the hard budget guard), then cost-of-error (picks the winning tier).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.schemas import TierConfig


@dataclass
class RoutingState:
    eligible_tiers: list[TierConfig]
    trace: list[str] = field(default_factory=list)

    # Set by connectivity_urgency policy.
    cost_of_error_multiplier: float = 1.0

    # Set by budget_pacing policy.
    pacing_ratio: float = 1.0
    pacing_multiplier: float = 1.0
    forced_tier: TierConfig | None = None

    def log(self, msg: str) -> None:
        self.trace.append(msg)
