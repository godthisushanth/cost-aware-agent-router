from app.ledger import Ledger
from app.policies import connectivity_urgency
from app.policies.base import RoutingState
from app.registry import TierRegistry
from app.schemas import RequestContext


def make_state(registry: TierRegistry) -> RoutingState:
    return RoutingState(eligible_tiers=registry.all())


def test_offline_restricts_to_local_tiers():
    registry = TierRegistry()
    ledger = Ledger()
    ctx = RequestContext(text="x", network_status="offline")
    state = make_state(registry)

    connectivity_urgency.apply(state, ctx, registry, ledger)

    assert all(t.local for t in state.eligible_tiers)
    assert len(state.eligible_tiers) >= 1


def test_degraded_allows_local_plus_cheapest_cloud():
    registry = TierRegistry()
    ledger = Ledger()
    ctx = RequestContext(text="x", network_status="degraded")
    state = make_state(registry)

    connectivity_urgency.apply(state, ctx, registry, ledger)

    names = {t.name for t in state.eligible_tiers}
    assert "cloud-premium" not in names  # the expensive tier shouldn't sneak in
    assert registry.cheapest_cloud_tier().name in names


def test_online_allows_all_tiers():
    registry = TierRegistry()
    ledger = Ledger()
    ctx = RequestContext(text="x", network_status="online")
    state = make_state(registry)

    connectivity_urgency.apply(state, ctx, registry, ledger)

    assert len(state.eligible_tiers) == len(registry.all())


def test_urgency_boost_applies_when_history_sparse():
    registry = TierRegistry()
    ledger = Ledger()  # no seeded outcomes at all
    ctx = RequestContext(text="x", intent_category="clinical_urgent", urgency="high")
    state = make_state(registry)

    connectivity_urgency.apply(state, ctx, registry, ledger)

    assert state.cost_of_error_multiplier == connectivity_urgency.URGENCY_MULTIPLIER["high"]


def test_urgency_boost_skipped_once_history_is_populated():
    registry = TierRegistry()
    ledger = Ledger()
    for _ in range(10):
        ledger.record_outcome("general_faq", "cloud-mid", was_wrong=False)
    ctx = RequestContext(text="x", intent_category="general_faq", urgency="high")
    state = make_state(registry)

    connectivity_urgency.apply(state, ctx, registry, ledger)

    assert state.cost_of_error_multiplier == 1.0
