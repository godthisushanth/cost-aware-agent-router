"""Cost-Aware Agent Router.

A router for LLM/agent requests that composes three policy layers —
budget pacing, cost-of-error minimization, and connectivity/urgency
awareness — instead of just picking "cheap model vs. expensive model" by
prompt difficulty. See README.md for the full pitch.
"""
