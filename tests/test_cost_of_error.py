from app.ledger import Ledger
from app.policies import cost_of_error
from app.policies.base import RoutingState
from app.registry import TierRegistry
from app.schemas import RequestContext


def test_cost_of_error_lookup_known_and_default_category():
    assert cost_of_error.cost_of_error_for("clinical_urgent") == 500.00
    assert cost_of_error.cost_of_error_for("general_faq") == 0.50
    # unknown category falls back to the configured default
    assert cost_of_error.cost_of_error_for("some_unlisted_category") == 5.00


def test_cheap_category_prefers_cheap_tier():
    registry = TierRegistry()
    ledger = Ledger()
    ctx = RequestContext(text="x", intent_category="general_faq", urgency="low")
    state = RoutingState(eligible_tiers=registry.all())

    tier, real_cost, expected_total = cost_of_error.apply(state, ctx, ledger)

    # Low cost-of-error category with real-ish error-rate priors: the cheap
    # local tier should win since being wrong barely matters here.
    assert tier.name == "local-small"


def test_expensive_category_prefers_reliable_tier():
    registry = TierRegistry()
    ledger = Ledger()
    ctx = RequestContext(text="x", intent_category="clinical_urgent", urgency="high")
    state = RoutingState(eligible_tiers=registry.all())
    # No connectivity/urgency policy ran, so cost_of_error_multiplier stays 1.0 --
    # exercise the raw category cost regardless.

    tier, real_cost, expected_total = cost_of_error.apply(state, ctx, ledger)

    # clinical_urgent's cost-of-error ($500) dominates the tiny inference-cost
    # differences between tiers, so the lowest-P(wrong) tier should win.
    assert tier.name == "cloud-premium"


def test_forced_tier_bypasses_minimization():
    registry = TierRegistry()
    ledger = Ledger()
    ctx = RequestContext(text="x", intent_category="clinical_urgent", urgency="high")
    forced = registry.get("local-small")
    state = RoutingState(eligible_tiers=registry.all(), forced_tier=forced)

    tier, real_cost, expected_total = cost_of_error.apply(state, ctx, ledger)

    assert tier.name == "local-small"
    assert real_cost == expected_total  # no P(wrong) term applied when forced
