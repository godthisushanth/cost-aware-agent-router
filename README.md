# Cost-Aware Agent Router

A router for LLM/agent requests that decides **which model tier to use** based
on three things most routers ignore: how you're pacing against a spend
budget, what a *wrong* answer actually costs downstream, and whether the
device even has network access right now.

## Why not just use RouteLLM / LiteLLM / vLLM Semantic Router / Not Diamond?

Those all solve a narrower problem well: given a prompt, predict whether a
cheap model is "good enough" or you need the expensive one. This router
answers a different question — **given a business budget, a request's
real-world stakes, and current connectivity, what should this cost?** —
by composing three policy layers none of the above have:

| Layer | What it does | Borrowed from |
|---|---|---|
| **Budget pacing** | Paces spend against a target curve over the day/period instead of a hard on/off cutoff — soft pressure toward cheaper tiers when running ahead of pace, relaxed toward premium tiers when running behind, with a hard guard once the period's budget is actually gone | Real-time ad-exchange budget pacing |
| **Cost-of-error** | Picks the tier minimizing `inference_cost + P(wrong) × cost_of_error`, where `cost_of_error` is a per-category dollar figure and `P(wrong)` is learned from real outcome data — not just "cheapest model that's probably fine" | Decision theory / expected-value routing |
| **Connectivity + urgency** | Filters tiers by real network status (offline devices physically can't reach a cloud model) and leans on task urgency as a prior for cost-of-error until real outcome data exists for a category | Field/edge deployment constraints |

Every decision returns a human-readable **trace** of which policy did what —
this is explainable by construction, not a black-box score.

## Interactive dashboard

```bash
python dashboard.py
```

Opens a browser UI (Gradio) with four tabs: a free-form "Explore a request"
form that keeps a running budget so you can watch pacing pressure build up
across submissions, plus three preset scenarios — field documentation,
customer support triage, and a CI/coding-agent PR review queue — each
charting cumulative spend against the ideal pacing curve and listing every
routing decision made. The three scenarios deliberately isolate different
policies: field documentation is the connectivity story, support triage is
the cost-of-error story, and the CI agent is the budget-pacing-under-bursty-load
story.

## Flagship scenario: multilingual field documentation

The demo (`examples/field_documentation_demo.py`) models a rural clinic +
agri-extension program in India: field workers record voice notes in Telugu,
Hindi, and English (the kind of transcript this router's sibling project,
[transcribe-language](https://github.com/godthisushanth/transcribe-language), produces), and each note needs
LLM-assisted summarization/triage. Connectivity is intermittent, the program
has a small fixed daily budget, and a wrong answer on a snakebite note is not
the same as a wrong answer on "what are the clinic's hours."

```bash
python -m examples.field_documentation_demo
```

This routes 15 sample notes across a simulated day with fluctuating
connectivity, and prints each routing decision plus its one-line reasoning,
then an end-of-day summary comparing actual spend to an "always
cloud-premium" baseline — the concrete number that shows what pacing +
cost-of-error-aware routing buys you, while confirming `clinical_urgent`
notes still get routed to the more reliable tier whenever budget and
connectivity allow it.

## How it works

```
RequestContext
      │
      ▼
┌─────────────────────┐   filters eligible tiers by network_status;
│ connectivity/urgency │   boosts cost-of-error via urgency when a
└─────────┬────────────┘   category has little/no outcome history yet
          ▼
┌─────────────────────┐   computes pacing_ratio = actual spend vs. ideal
│    budget pacing     │   spend-so-far curve; sets a cost multiplier;
└─────────┬────────────┘   hard guard forces the cheapest eligible tier
          ▼                 if the period's budget is exhausted
┌─────────────────────┐   picks the tier minimizing
│    cost-of-error     │   inference_cost × pacing_multiplier
└─────────┬────────────┘   + P(wrong | category, tier) × cost_of_error
          ▼
   RoutingDecision (chosen tier, expected cost, full trace)
```

`P(wrong | category, tier)` is Laplace-smoothed toward each tier's configured
prior error rate (`data/tiers.yaml`) so a category with little history
doesn't get a wildly overconfident estimate; it converges to the empirical
frequency as `data/cost_of_error_outcomes.csv` / reported `/outcome` data
accumulates.

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# run the flagship demo (no API keys, no network calls)
python -m examples.field_documentation_demo

# or run it as a service
uvicorn app.main:app --reload
```

```bash
curl -X POST http://127.0.0.1:8000/route \
  -H "Content-Type: application/json" \
  -d '{
        "text": "snakebite while working in field",
        "intent_category": "clinical_urgent",
        "urgency": "high",
        "network_status": "offline",
        "budget_id": "rural-clinic-1"
      }'
```

## API

- `POST /route` — `RequestContext` in, `RoutingDecision` out (chosen tier,
  expected cost, pacing ratio, full reasoning trace).
- `POST /outcome` — report whether a routed request's answer was actually
  wrong, feeding future `P(wrong)` estimates.
- `GET /budget/{budget_id}` — current pacing status for a budget (spend so
  far vs. ideal-at-this-point-in-day curve, remaining budget).
- `GET /health`

## Configuration

- `data/tiers.yaml` — the model tiers the router can choose between (cost per
  1k tokens, whether it's local/offline-capable, prior error rate).
- `data/cost_of_error_categories.yaml` — dollar cost of a wrong answer per
  intent category. **These are the numbers that make routing decisions
  reflect actual business risk** — replace the illustrative defaults with
  real figures (refund amounts, escalation-handling cost, clinical risk
  estimates) for your use case.
- `data/cost_of_error_outcomes.csv` — seed historical outcome data (synthetic
  example included) used to estimate `P(wrong | category, tier)`.

## Testing

```bash
pytest tests/
```

Covers the pacing controller's math (under/at/over pace, and the hard
budget guard), cost-of-error tier selection with both sparse and populated
outcome data, connectivity filtering for all three network states, and
integration tests through both `RouterEngine` and the FastAPI layer.

## Not doing (yet)

- **No real LLM provider is wired up** — `MockProvider`
  (`app/providers/mock.py`) simulates cost/latency/success so the whole
  system runs with zero API keys. `app/providers/base.py` is the extension
  point for a real OpenAI-compatible client or a local Ollama backend for
  the `local-small` tier.
- **No auth or multi-tenant hardening** — `budget_id` is a plain string and
  the service holds one process-wide SQLite ledger. Fine for a prototype/demo,
  not for production multi-tenant use as-is.
- **Linear pacing curve only** — the ideal-spend curve is a straight line
  across the day; a real deployment with a known diurnal traffic pattern
  would want a shaped curve instead (see `policies/budget_pacing.py`).
