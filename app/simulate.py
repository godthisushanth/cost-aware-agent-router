"""Shared "simulate a day of requests through the router" helper.

Used by both examples/field_documentation_demo.py (terminal output) and
dashboard.py (Gradio charts/tables), so the two present the same underlying
simulation rather than drifting apart.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Callable

from app.providers.mock import MockProvider
from app.router import RouterEngine
from app.schemas import RequestContext

SECONDS_PER_DAY = 86400.0


@dataclass
class SimulationRecord:
    index: int
    time_fraction: float
    network_status: str
    urgency: str
    category: str
    chosen_tier: str
    cost: float
    pacing_ratio: float
    reasoning: str  # last trace line -- the "why" for this one decision


@dataclass
class SimulationSummary:
    records: list[SimulationRecord]
    actual_total: float
    baseline_total: float
    baseline_tier: str

    @property
    def savings(self) -> float:
        return self.baseline_total - self.actual_total

    @property
    def savings_pct(self) -> float:
        return (self.savings / self.baseline_total * 100) if self.baseline_total else 0.0

    def tier_counts_for_category(self, category: str) -> Counter:
        return Counter(r.chosen_tier for r in self.records if r.category == category)


def simulate_day(
    engine: RouterEngine,
    items: list[dict],
    budget_id: str,
    daily_budget: float,
    day_start: float,
    connectivity_fn: Callable[[float], str] | None = None,
    est_input_tokens: int = 250,
    est_output_tokens: int = 150,
    baseline_tier: str = "cloud-premium",
    provider_seed: int = 7,
) -> SimulationSummary:
    """Route `items` across a simulated day, spread evenly, against `daily_budget`.

    Each item dict needs `text`, `intent_category`, `urgency`; `network_status`
    is optional per item and falls back to `connectivity_fn(time_fraction)`
    (or "online" if neither is given). Also invokes MockProvider and reports
    the (simulated) outcome back to the ledger, so P(wrong) estimates evolve
    across the simulated day the same way they would in the live service.
    """
    engine.budgets[budget_id] = daily_budget
    provider = MockProvider(seed=provider_seed)
    baseline = engine.registry.get(baseline_tier)
    baseline_unit_cost = (
        (est_input_tokens / 1000) * baseline.cost_per_1k_input
        + (est_output_tokens / 1000) * baseline.cost_per_1k_output
    )

    records: list[SimulationRecord] = []
    actual_total = 0.0
    n = len(items)

    for i, item in enumerate(items):
        time_fraction = i / max(1, n - 1)
        now = day_start + time_fraction * SECONDS_PER_DAY
        network_status = item.get("network_status") or (
            connectivity_fn(time_fraction) if connectivity_fn else "online"
        )

        ctx = RequestContext(
            text=item["text"],
            intent_category=item["intent_category"],
            urgency=item.get("urgency", "low"),
            network_status=network_status,
            budget_id=budget_id,
            est_input_tokens=est_input_tokens,
            est_output_tokens=est_output_tokens,
        )

        decision = engine.route(ctx, now=now)
        actual_total += decision.expected_inference_cost

        result = provider.invoke(engine.registry.get(decision.chosen_tier), ctx)
        engine.ledger.record_outcome(ctx.intent_category, decision.chosen_tier, not result.succeeded)

        records.append(
            SimulationRecord(
                index=i + 1,
                time_fraction=time_fraction,
                network_status=network_status,
                urgency=ctx.urgency,
                category=ctx.intent_category,
                chosen_tier=decision.chosen_tier,
                cost=decision.expected_inference_cost,
                pacing_ratio=decision.pacing_ratio,
                reasoning=decision.trace[-1],
            )
        )

    return SimulationSummary(
        records=records,
        actual_total=actual_total,
        baseline_total=baseline_unit_cost * n,
        baseline_tier=baseline_tier,
    )
