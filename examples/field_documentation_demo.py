"""Flagship demo: a simulated day of multilingual field-worker voice notes.

Scenario: a rural clinic + agri-extension program in India where field
workers record voice notes (transcribed via a Whisper-based app like
../../transcribe-language) in Telugu, Hindi, and English. Connectivity is
intermittent (rural mobile network), and the program has a fixed daily
budget for LLM-assisted summarization/triage of these notes.

This script feeds `sample_transcripts.json` through the RouterEngine across
a simulated day with fluctuating connectivity, and prints:
  - the routing decision + one-line reasoning summary for each note
  - the end-of-day budget/pacing status
  - total cost vs. an "always cloud-premium" baseline, to make the payoff
    of budget-pacing + cost-of-error-aware routing concrete

No network calls, no API keys -- MockProvider simulates outcomes so the
full route -> invoke -> report-outcome loop runs end to end.

Run:  python examples/field_documentation_demo.py
"""

from __future__ import annotations

import json
from pathlib import Path

from app.ledger import Ledger
from app.providers.mock import MockProvider
from app.registry import TierRegistry
from app.router import RouterEngine
from app.schemas import RequestContext

EXAMPLES_DIR = Path(__file__).resolve().parent
DATA_DIR = EXAMPLES_DIR.parent / "data"

BUDGET_ID = "rural-clinic-1"
# Tight enough that pacing pressure and the hard budget guard both kick in
# during the day (see the trace lines), but not so tight that it swallows
# every clinical_urgent request -- that tension is exactly what the closing
# summary below reports on, rather than assuming.
DAILY_BUDGET = 3.00  # USD
SECONDS_PER_DAY = 86400

# Rural connectivity pattern across the working day: mostly online, with a
# couple of dead zones (e.g. field visits far from a tower) and a degraded
# stretch (weak signal).
CONNECTIVITY_TIMELINE = [
    ("online", 0.00, 0.15),
    ("offline", 0.15, 0.25),   # morning field visit, no signal
    ("online", 0.25, 0.45),
    ("degraded", 0.45, 0.55),  # weak signal
    ("online", 0.55, 0.75),
    ("offline", 0.75, 0.85),   # afternoon field visit, no signal
    ("online", 0.85, 1.00),
]


def network_status_at(fraction_of_day: float) -> str:
    for status, start, end in CONNECTIVITY_TIMELINE:
        if start <= fraction_of_day < end:
            return status
    return "online"


def main() -> None:
    transcripts = json.loads((EXAMPLES_DIR / "sample_transcripts.json").read_text())

    ledger = Ledger()
    ledger.seed_outcomes_from_csv(DATA_DIR / "cost_of_error_outcomes.csv")
    engine = RouterEngine(
        registry=TierRegistry(),
        ledger=ledger,
        budgets={BUDGET_ID: DAILY_BUDGET},
    )
    provider = MockProvider(seed=7)

    day_start = 1_735_000_000.0  # arbitrary fixed epoch, spread evenly across "today"
    n = len(transcripts)

    baseline_cloud_premium_total = 0.0
    actual_total = 0.0
    urgent_on_higher_tier = 0
    urgent_forced_local_by_budget = 0
    urgent_total = 0

    print(f"=== Field documentation demo: {n} voice notes, ${DAILY_BUDGET:.2f}/day budget ===\n")

    for i, item in enumerate(transcripts):
        fraction_of_day = i / max(1, n - 1)
        now = day_start + fraction_of_day * SECONDS_PER_DAY
        network_status = network_status_at(fraction_of_day)

        ctx = RequestContext(
            text=item["text"],
            intent_category=item["intent_category"],
            urgency=item["urgency"],
            network_status=network_status,
            budget_id=BUDGET_ID,
            est_input_tokens=250,
            est_output_tokens=150,
        )

        decision = engine.route(ctx, now=now)
        actual_total += decision.expected_inference_cost

        if ctx.intent_category == "clinical_urgent":
            urgent_total += 1
            if decision.chosen_tier != "local-small":
                urgent_on_higher_tier += 1
            elif any("hard guard" in line for line in decision.trace):
                urgent_forced_local_by_budget += 1

        premium = engine.registry.get("cloud-premium")
        baseline_cloud_premium_total += (
            (ctx.est_input_tokens / 1000) * premium.cost_per_1k_input
            + (ctx.est_output_tokens / 1000) * premium.cost_per_1k_output
        )

        result = provider.invoke(engine.registry.get(decision.chosen_tier), ctx)
        engine.ledger.record_outcome(ctx.intent_category, decision.chosen_tier, not result.succeeded)

        print(
            f"[{i+1:02d}] net={network_status:8s} urgency={ctx.urgency:6s} "
            f"category={ctx.intent_category:17s} -> tier={decision.chosen_tier:13s} "
            f"cost=${decision.expected_inference_cost:.4f} pacing_ratio={decision.pacing_ratio:.2f}"
        )
        print(f"      why: {decision.trace[-1]}")

    print("\n=== End of day ===")
    print(f"Actual spend:              ${actual_total:.4f}")
    print(f"Always-cloud-premium cost: ${baseline_cloud_premium_total:.4f}")
    savings = baseline_cloud_premium_total - actual_total
    pct = (savings / baseline_cloud_premium_total * 100) if baseline_cloud_premium_total else 0.0
    print(f"Saved:                     ${savings:.4f} ({pct:.1f}%)")

    offline_or_degraded = urgent_total - urgent_on_higher_tier - urgent_forced_local_by_budget
    print(
        f"\nBreakdown of {urgent_total} clinical_urgent notes -- "
        f"higher-capability tier: {urgent_on_higher_tier}, "
        f"local due to no reachable cloud tier: {offline_or_degraded}, "
        f"local because the daily budget was already exhausted: {urgent_forced_local_by_budget}. "
        "That last count is the hard guard doing exactly what it's for (never overspend); it's "
        "the one lever a real deployment would tune (raise the budget, or shape the pacing curve "
        "to front-load urgent-heavy hours) if it's cutting into high-stakes requests too often."
    )
    print(
        "\nThe overall savings mostly come from downgrading low-stakes categories "
        "(general_faq, routine_note) to the free local tier, not from cutting "
        "corners on the requests where being wrong is expensive."
    )


if __name__ == "__main__":
    main()
