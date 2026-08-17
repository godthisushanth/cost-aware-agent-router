"""Pydantic models shared across the router, policies, and API layer."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Urgency = Literal["low", "medium", "high"]
NetworkStatus = Literal["online", "degraded", "offline"]


class TierConfig(BaseModel):
    """A candidate model/agent tier the router can send a request to."""

    name: str
    provider: str
    local: bool
    requires_network: bool
    cost_per_1k_input: float
    cost_per_1k_output: float
    capability_score: float
    assumed_error_rate: float = Field(
        description="Prior P(wrong) used when there's no/little outcome history "
        "for a given (category, tier) pair yet."
    )


class RequestContext(BaseModel):
    """Everything the router needs to know about one incoming request."""

    text: str = Field(description="The request/transcript text, for reference and logging.")
    intent_category: str = Field(
        default="general_faq",
        description="Category used to look up cost-of-error and historical P(wrong).",
    )
    urgency: Urgency = "low"
    network_status: NetworkStatus = "online"
    budget_id: str = Field(default="default", description="Which spend ledger/budget this counts against.")
    est_input_tokens: int = 200
    est_output_tokens: int = 200


class RoutingDecision(BaseModel):
    """The router's output: which tier to use, and why."""

    chosen_tier: str
    expected_inference_cost: float
    expected_total_cost: float = Field(
        description="expected_inference_cost + P(wrong) * cost_of_error, after pacing adjustment."
    )
    pacing_ratio: float
    pacing_multiplier: float
    trace: list[str] = Field(default_factory=list, description="Human-readable reasoning steps.")


class OutcomeReport(BaseModel):
    """Reported after a request completes, to feed future cost-of-error learning."""

    intent_category: str
    tier: str
    was_wrong: bool


class BudgetStatus(BaseModel):
    budget_id: str
    daily_budget: float
    spend_so_far: float
    ideal_spend_so_far: float
    remaining: float
    pacing_ratio: float
