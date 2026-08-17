"""Flagship demo: a simulated day of multilingual field-worker voice notes.

Scenario: a rural clinic + agri-extension program in India where field
workers record voice notes (transcribed via a Whisper-based app like
../../transcribe-language) in Telugu, Hindi, and English. Connectivity is
intermittent (rural mobile network), and the program has a fixed daily
budget for LLM-assisted summarization/triage of these notes.

This script feeds `sample_transcripts.json` through the RouterEngine across
a simulated day with fluctuating connectivity (via app.simulate.simulate_day,
the same helper dashboard.py uses), and prints:
  - the routing decision + one-line reasoning summary for each note
  - total cost vs. an "always cloud-premium" baseline, to make the payoff
    of budget-pacing + cost-of-error-aware routing concrete
  - a breakdown of how clinical_urgent notes specifically were routed

No network calls, no API keys -- MockProvider simulates outcomes so the
full route -> invoke -> report-outcome loop runs end to end.

Run:  python -m examples.field_documentation_demo
"""

from __future__ import annotations

import json
from pathlib import Path

from app.ledger import Ledger
from app.registry import TierRegistry
from app.router import RouterEngine
from app.simulate import simulate_day

EXAMPLES_DIR = Path(__file__).resolve().parent
DATA_DIR = EXAMPLES_DIR.parent / "data"

BUDGET_ID = "rural-clinic-1"
# Tight enough that pacing pressure and the hard budget guard both kick in
# during the day (see the trace lines), but not so tight that it swallows
# every clinical_urgent request -- that tension is exactly what the closing
# summary below reports on, rather than assuming.
DAILY_BUDGET = 3.00  # USD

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
    engine = RouterEngine(registry=TierRegistry(), ledger=ledger)

    print(f"=== Field documentation demo: {len(transcripts)} voice notes, ${DAILY_BUDGET:.2f}/day budget ===\n")

    summary = simulate_day(
        engine=engine,
        items=transcripts,
        budget_id=BUDGET_ID,
        daily_budget=DAILY_BUDGET,
        day_start=1_735_000_000.0,  # arbitrary fixed epoch, spread evenly across "today"
        connectivity_fn=network_status_at,
    )

    for r in summary.records:
        print(
            f"[{r.index:02d}] net={r.network_status:8s} urgency={r.urgency:6s} "
            f"category={r.category:17s} -> tier={r.chosen_tier:13s} "
            f"cost=${r.cost:.4f} pacing_ratio={r.pacing_ratio:.2f}"
        )
        print(f"      why: {r.reasoning}")

    print("\n=== End of day ===")
    print(f"Actual spend:              ${summary.actual_total:.4f}")
    print(f"Always-{summary.baseline_tier} cost: ${summary.baseline_total:.4f}")
    print(f"Saved:                     ${summary.savings:.4f} ({summary.savings_pct:.1f}%)")

    tiers = summary.tier_counts_for_category("clinical_urgent")
    urgent_total = sum(tiers.values())
    higher_tier = tiers.get("cloud-mid", 0) + tiers.get("cloud-premium", 0)
    local_count = tiers.get("local-small", 0)
    forced_by_budget = sum(
        1
        for r in summary.records
        if r.category == "clinical_urgent" and r.chosen_tier == "local-small" and "hard guard" in r.reasoning
    )
    offline_or_degraded = local_count - forced_by_budget

    print(
        f"\nBreakdown of {urgent_total} clinical_urgent notes -- "
        f"higher-capability tier: {higher_tier}, "
        f"local due to no reachable cloud tier: {offline_or_degraded}, "
        f"local because the daily budget was already exhausted: {forced_by_budget}. "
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
