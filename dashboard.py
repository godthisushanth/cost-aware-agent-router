"""Interactive Gradio dashboard for the Cost-Aware Agent Router.

Run:  python dashboard.py
Then open the printed URL (usually http://127.0.0.1:7860).

Tabs:
  - "Explore a request": submit any single request by hand and see the
    router's chosen tier + full reasoning trace. Uses a persistent budget so
    repeated submissions show pacing pressure build up in real time.
  - Three preset scenarios (field documentation, support triage, CI/coding
    agent) -- each simulates a full day/queue and charts the budget pacing
    curve plus a table of every decision made, so you can see which policy
    layer is doing the work in each kind of use case.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import gradio as gr
import pandas as pd
import yaml

from app.ledger import Ledger
from app.policies.budget_pacing import day_period
from app.registry import TierRegistry
from app.router import RouterEngine
from app.schemas import RequestContext
from app.simulate import SimulationSummary, simulate_day
from examples.field_documentation_demo import network_status_at as field_doc_network_status_at

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
EXAMPLES_DIR = ROOT / "examples"
OUTCOMES_CSV = DATA_DIR / "cost_of_error_outcomes.csv"

CATEGORIES = sorted(
    yaml.safe_load((DATA_DIR / "cost_of_error_categories.yaml").read_text())["categories"].keys()
)

# ---------------------------------------------------------------------------
# "Explore a request" -- one persistent engine so repeated submissions show
# pacing pressure accumulate, like a real deployment would.
# ---------------------------------------------------------------------------

EXPLORER_BUDGET_ID = "explorer-budget"
_explorer_ledger = Ledger()
_explorer_ledger.seed_outcomes_from_csv(OUTCOMES_CSV)
explorer_engine = RouterEngine(registry=TierRegistry(), ledger=_explorer_ledger)


def _budget_status_md(engine: RouterEngine, budget_id: str) -> str:
    daily_budget = engine.daily_budget_for(budget_id)
    now = time.time()
    period_start, period_end = day_period(now)
    elapsed_fraction = min(1.0, max(0.0, (now - period_start) / (period_end - period_start)))
    ideal_spend = daily_budget * elapsed_fraction
    actual_spend = engine.ledger.spend_in_period(budget_id, period_start, period_end)
    remaining = max(0.0, daily_budget - actual_spend)
    return (
        f"**Budget `{budget_id}`**: spent ${actual_spend:.4f} of ${daily_budget:.2f} today "
        f"(ideal pace at this point: ${ideal_spend:.4f}) -- ${remaining:.4f} remaining."
    )


def route_request(
    text: str,
    category: str,
    urgency: str,
    network_status: str,
    daily_budget: float,
    input_tokens: int,
    output_tokens: int,
):
    if not text.strip():
        return "*(enter some request text first)*", "", _budget_status_md(explorer_engine, EXPLORER_BUDGET_ID)

    explorer_engine.budgets[EXPLORER_BUDGET_ID] = daily_budget
    ctx = RequestContext(
        text=text,
        intent_category=category,
        urgency=urgency,
        network_status=network_status,
        budget_id=EXPLORER_BUDGET_ID,
        est_input_tokens=int(input_tokens),
        est_output_tokens=int(output_tokens),
    )
    decision = explorer_engine.route(ctx)

    decision_md = (
        f"### Chosen tier: `{decision.chosen_tier}`\n"
        f"- Real inference cost: **${decision.expected_inference_cost:.4f}**\n"
        f"- Expected total cost (incl. risk of being wrong): **${decision.expected_total_cost:.4f}**\n"
        f"- Pacing ratio: **{decision.pacing_ratio:.2f}** (cost multiplier: {decision.pacing_multiplier:.2f}x)"
    )
    trace_md = "\n".join(f"{i + 1}. {line}" for i, line in enumerate(decision.trace))
    return decision_md, trace_md, _budget_status_md(explorer_engine, EXPLORER_BUDGET_ID)


def reset_explorer_budget():
    explorer_engine.ledger.clear_spend(EXPLORER_BUDGET_ID)
    return _budget_status_md(explorer_engine, EXPLORER_BUDGET_ID)


# ---------------------------------------------------------------------------
# Preset scenarios -- each gets a fresh engine/ledger per run so results are
# reproducible and don't bleed into each other or the explorer tab.
# ---------------------------------------------------------------------------


def _fresh_engine() -> RouterEngine:
    ledger = Ledger()
    ledger.seed_outcomes_from_csv(OUTCOMES_CSV)
    return RouterEngine(registry=TierRegistry(), ledger=ledger)


def _chart_df(summary: SimulationSummary, daily_budget: float) -> pd.DataFrame:
    rows = []
    cumulative = 0.0
    for r in summary.records:
        cumulative += r.cost
        rows.append({"step": r.index, "series": "actual spend", "value": cumulative})
        rows.append({"step": r.index, "series": "ideal pace", "value": daily_budget * r.time_fraction})
    return pd.DataFrame(rows)


def _table_df(summary: SimulationSummary) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "#": r.index,
                "network": r.network_status,
                "urgency": r.urgency,
                "category": r.category,
                "tier": r.chosen_tier,
                "cost": round(r.cost, 4),
                "pacing_ratio": round(r.pacing_ratio, 2),
                "why": r.reasoning,
            }
            for r in summary.records
        ]
    )


def _summary_md(summary: SimulationSummary, critical_category: str, critical_label: str) -> str:
    counts = summary.tier_counts_for_category(critical_category)
    total = sum(counts.values())
    higher = counts.get("cloud-mid", 0) + counts.get("cloud-premium", 0)
    local = counts.get("local-small", 0)
    return (
        f"**Spend:** ${summary.actual_total:.4f} vs. an always-{summary.baseline_tier} baseline of "
        f"${summary.baseline_total:.4f} -- **saved {summary.savings_pct:.1f}%** "
        f"(${summary.savings:.4f}).\n\n"
        f"**{critical_label}:** {total} total -- {higher} routed to a higher-capability tier, "
        f"{local} stayed on the free local tier."
    )


def run_field_documentation(daily_budget: float):
    items = json.loads((EXAMPLES_DIR / "sample_transcripts.json").read_text())
    summary = simulate_day(
        engine=_fresh_engine(),
        items=items,
        budget_id="rural-clinic-1",
        daily_budget=daily_budget,
        day_start=1_735_000_000.0,
        connectivity_fn=field_doc_network_status_at,
    )
    return (
        _chart_df(summary, daily_budget),
        _table_df(summary),
        _summary_md(summary, "clinical_urgent", "Clinical-urgent notes"),
    )


def run_support_triage(daily_budget: float):
    items = json.loads((EXAMPLES_DIR / "sample_support_tickets.json").read_text())
    summary = simulate_day(
        engine=_fresh_engine(),
        items=items,
        budget_id="support-queue-1",
        daily_budget=daily_budget,
        day_start=1_735_100_000.0,
    )
    return (
        _chart_df(summary, daily_budget),
        _table_df(summary),
        _summary_md(summary, "compliance_question", "Compliance-question tickets"),
    )


def run_ci_agent(daily_budget: float):
    items = json.loads((EXAMPLES_DIR / "sample_pr_reviews.json").read_text())
    summary = simulate_day(
        engine=_fresh_engine(),
        items=items,
        budget_id="ci-sprint-1",
        daily_budget=daily_budget,
        day_start=1_735_200_000.0,
        est_input_tokens=600,
        est_output_tokens=300,
    )
    return (
        _chart_df(summary, daily_budget),
        _table_df(summary),
        _summary_md(summary, "production_pr_review", "Production-branch PR reviews"),
    )


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

with gr.Blocks(title="Cost-Aware Agent Router") as demo:
    gr.Markdown(
        "# Cost-Aware Agent Router\n"
        "Routes a request to a model tier by composing **budget pacing**, "
        "**cost-of-error**, and **connectivity/urgency** policies -- see "
        "`README.md` for the full pitch. Every decision below shows its full "
        "reasoning trace, not just a final answer."
    )

    with gr.Tabs():
        with gr.Tab("Explore a request"):
            gr.Markdown(
                "Submit any request by hand. This tab keeps one running budget "
                "(`explorer-budget`) across submissions, so send a few in a row "
                "to watch the pacing ratio climb and the hard guard kick in."
            )
            with gr.Row():
                with gr.Column():
                    text_in = gr.Textbox(
                        label="Request text",
                        placeholder="e.g. snakebite while working in field",
                        lines=3,
                    )
                    category_in = gr.Dropdown(choices=CATEGORIES, value=CATEGORIES[0], label="Intent category")
                    urgency_in = gr.Radio(["low", "medium", "high"], value="low", label="Urgency")
                    network_in = gr.Radio(
                        ["online", "degraded", "offline"], value="online", label="Network status"
                    )
                    with gr.Row():
                        input_tokens_in = gr.Slider(50, 2000, value=250, step=10, label="Est. input tokens")
                        output_tokens_in = gr.Slider(50, 2000, value=150, step=10, label="Est. output tokens")
                    daily_budget_in = gr.Slider(0.10, 10.0, value=2.0, step=0.10, label="Daily budget (USD)")
                    with gr.Row():
                        route_btn = gr.Button("Route this request", variant="primary")
                        reset_btn = gr.Button("Reset today's spend")
                with gr.Column():
                    decision_out = gr.Markdown(label="Decision")
                    budget_out = gr.Markdown(_budget_status_md(explorer_engine, EXPLORER_BUDGET_ID))
                    trace_out = gr.Textbox(label="Reasoning trace", lines=8, interactive=False)

            route_btn.click(
                route_request,
                inputs=[
                    text_in,
                    category_in,
                    urgency_in,
                    network_in,
                    daily_budget_in,
                    input_tokens_in,
                    output_tokens_in,
                ],
                outputs=[decision_out, trace_out, budget_out],
            )
            reset_btn.click(reset_explorer_budget, outputs=[budget_out])

        def _scenario_tab(title: str, description: str, run_fn, default_budget: float):
            with gr.Tab(title):
                gr.Markdown(description)
                budget_slider = gr.Slider(0.10, 20.0, value=default_budget, step=0.10, label="Daily budget (USD)")
                run_btn = gr.Button("Simulate", variant="primary")
                chart = gr.LinePlot(x="step", y="value", color="series", height=300, label="Spend vs. ideal pace")
                summary_md = gr.Markdown()
                table = gr.Dataframe(label="Decisions", wrap=True)
                run_btn.click(run_fn, inputs=[budget_slider], outputs=[chart, table, summary_md])

        _scenario_tab(
            "Field documentation",
            "Rural clinic + agri-extension field notes in Telugu/Hindi/English, with intermittent "
            "connectivity. Watch connectivity force local-only routing during offline windows, and the "
            "hard budget guard kick in later in the day.",
            run_field_documentation,
            default_budget=3.00,
        )
        _scenario_tab(
            "Customer support triage",
            "A support queue where a 'compliance question' ticket is rare but far more expensive to get "
            "wrong than a FAQ. Always online -- this scenario is about cost-of-error, not connectivity.",
            run_support_triage,
            default_budget=2.00,
        )
        _scenario_tab(
            "CI / coding agent",
            "A day of PRs opening against a coding agent: many cheap draft-branch reviews, a handful of "
            "production-branch changes. Watch budget pacing let production PRs keep the reliable tier "
            "even as draft-PR volume tries to eat the budget.",
            run_ci_agent,
            default_budget=4.00,
        )

if __name__ == "__main__":
    demo.launch()
