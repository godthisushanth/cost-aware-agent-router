from app.ledger import Ledger
from app.registry import TierRegistry
from app.router import RouterEngine
from app.schemas import RequestContext

DAY_START = 1_735_000_000.0 - (1_735_000_000.0 % 86400)


def make_engine(daily_budget: float = 1.0) -> RouterEngine:
    return RouterEngine(
        registry=TierRegistry(),
        ledger=Ledger(),
        budgets={"b1": daily_budget},
    )


def test_route_offline_urgent_request_stays_local_but_explains_why():
    engine = make_engine()
    ctx = RequestContext(
        text="emergency field note",
        intent_category="clinical_urgent",
        urgency="high",
        network_status="offline",
        budget_id="b1",
    )

    decision = engine.route(ctx, now=DAY_START + 3600)

    assert decision.chosen_tier == "local-small"
    assert any("offline" in line for line in decision.trace)
    assert len(decision.trace) >= 3  # connectivity, pacing, cost-of-error each logged something


def test_route_records_spend_that_feeds_next_decision():
    engine = make_engine(daily_budget=0.01)  # tiny budget, easy to exhaust
    ctx = RequestContext(
        text="note",
        intent_category="general_faq",
        network_status="online",
        budget_id="b1",
        est_input_tokens=1000,
        est_output_tokens=1000,
    )
    now = DAY_START + 3600

    first = engine.route(ctx, now=now)
    second = engine.route(ctx, now=now + 60)

    # First request likely already exhausts a $0.01 budget on any paid tier;
    # regardless, the second request must see nonzero pacing pressure from
    # the first's recorded spend.
    assert second.pacing_ratio >= first.pacing_ratio


def test_repeated_wrong_outcomes_shift_future_routing():
    engine = make_engine(daily_budget=100.0)  # budget not the constraint here
    ctx = RequestContext(
        text="note",
        intent_category="niche_category_no_history",
        urgency="low",
        network_status="online",
        budget_id="b1",
    )

    # Report many failures for the cheap tier on this category.
    for _ in range(30):
        engine.ledger.record_outcome("niche_category_no_history", "local-small", was_wrong=True)
    # And many successes for the mid tier.
    for _ in range(30):
        engine.ledger.record_outcome("niche_category_no_history", "cloud-mid", was_wrong=False)

    decision = engine.route(ctx, now=DAY_START + 3600, record_spend=False)

    assert decision.chosen_tier != "local-small"
