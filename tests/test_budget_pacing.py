from app.ledger import Ledger
from app.policies import budget_pacing
from app.policies.base import RoutingState
from app.registry import TierRegistry
from app.schemas import RequestContext

DAY_START = 1_735_000_000.0 - (1_735_000_000.0 % 86400)


def make_state(registry: TierRegistry) -> RoutingState:
    return RoutingState(eligible_tiers=registry.all())


def test_no_spend_yet_is_normal_pace():
    registry = TierRegistry()
    ledger = Ledger()
    ctx = RequestContext(text="x", budget_id="b1")
    state = make_state(registry)

    budget_pacing.apply(state, ctx, ledger, daily_budget=1.0, now=DAY_START + 3600)

    assert state.forced_tier is None
    assert 0.0 <= state.pacing_ratio <= 1.0


def test_overspending_inflates_multiplier():
    registry = TierRegistry()
    ledger = Ledger()
    ctx = RequestContext(text="x", budget_id="b1")
    now = DAY_START + 3600  # 1 hour into the day (~4% elapsed)
    # Spend way more than the ideal-at-this-point-in-day amount.
    ledger.record_spend("b1", amount=0.5, tier="cloud-premium", ts=now - 60)

    state = make_state(registry)
    budget_pacing.apply(state, ctx, ledger, daily_budget=1.0, now=now)

    assert state.pacing_ratio > 1.0
    assert state.pacing_multiplier > 1.0
    assert any("pacing_ratio" in line for line in state.trace)


def test_underspending_relaxes_multiplier():
    registry = TierRegistry()
    ledger = Ledger()
    ctx = RequestContext(text="x", budget_id="b1")
    now = DAY_START + 80000  # nearly end of day, ~93% elapsed
    # No spend at all despite the day nearly over.
    state = make_state(registry)

    budget_pacing.apply(state, ctx, ledger, daily_budget=1.0, now=now)

    assert state.pacing_ratio < budget_pacing.UNDERSPEND_THRESHOLD
    assert state.pacing_multiplier < 1.0


def test_hard_guard_forces_cheapest_when_budget_exhausted():
    registry = TierRegistry()
    ledger = Ledger()
    ctx = RequestContext(text="x", budget_id="b1")
    now = DAY_START + 3600
    ledger.record_spend("b1", amount=5.0, tier="cloud-premium", ts=now - 60)

    state = make_state(registry)
    budget_pacing.apply(state, ctx, ledger, daily_budget=1.0, now=now)

    assert state.forced_tier is not None
    assert state.forced_tier.name == registry.cheapest_tier().name
    assert any("hard guard" in line for line in state.trace)
