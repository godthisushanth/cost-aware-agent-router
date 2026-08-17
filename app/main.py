"""FastAPI service exposing the router.

    POST /route              -> RequestContext in, RoutingDecision out
    POST /outcome             -> report an actual outcome, feeds future P(wrong) estimates
    GET  /budget/{budget_id}   -> current pacing status for a budget
    GET  /health

Run with:  uvicorn app.main:app --reload
"""

from __future__ import annotations

import time
from pathlib import Path

from fastapi import FastAPI, HTTPException

from app.ledger import Ledger
from app.policies.budget_pacing import day_period
from app.registry import TierRegistry
from app.router import RouterEngine
from app.schemas import BudgetStatus, OutcomeReport, RequestContext, RoutingDecision

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

app = FastAPI(
    title="Cost-Aware Agent Router",
    description="Routes agent requests by budget pacing, cost-of-error, and connectivity/urgency.",
)

# Single process-wide engine for this demo service (see README limitations
# re: multi-tenant/production hardening).
_ledger = Ledger()
_ledger.seed_outcomes_from_csv(DATA_DIR / "cost_of_error_outcomes.csv")
engine = RouterEngine(registry=TierRegistry(), ledger=_ledger)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/route", response_model=RoutingDecision)
def route(ctx: RequestContext) -> RoutingDecision:
    return engine.route(ctx)


@app.post("/outcome")
def report_outcome(report: OutcomeReport) -> dict:
    engine.ledger.record_outcome(report.intent_category, report.tier, report.was_wrong)
    return {"status": "recorded"}


@app.get("/budget/{budget_id}", response_model=BudgetStatus)
def budget_status(budget_id: str) -> BudgetStatus:
    daily_budget = engine.daily_budget_for(budget_id)
    now = time.time()
    period_start, period_end = day_period(now)
    elapsed_fraction = min(1.0, max(0.0, (now - period_start) / (period_end - period_start)))
    ideal_spend = daily_budget * elapsed_fraction
    actual_spend = engine.ledger.spend_in_period(budget_id, period_start, period_end)
    pacing_ratio = actual_spend / max(ideal_spend, daily_budget * 0.01 + 1e-6)

    return BudgetStatus(
        budget_id=budget_id,
        daily_budget=daily_budget,
        spend_so_far=actual_spend,
        ideal_spend_so_far=ideal_spend,
        remaining=max(0.0, daily_budget - actual_spend),
        pacing_ratio=pacing_ratio,
    )
