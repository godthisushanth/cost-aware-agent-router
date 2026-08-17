"""Provider interface: how a chosen tier actually gets invoked.

The router only decides *which tier*; a Provider is what actually calls that
tier's model. `MockProvider` (the only one wired up today) simulates
latency/cost/success so the whole system runs with zero API keys. To add a
real backend (OpenAI-compatible endpoint, Ollama for the local tier, etc.),
implement this interface and wire it into the tier's `provider` field in
data/tiers.yaml.
"""

from __future__ import annotations

from typing import Protocol

from app.schemas import RequestContext, TierConfig


class InvokeResult:
    def __init__(self, output_text: str, latency_s: float, succeeded: bool):
        self.output_text = output_text
        self.latency_s = latency_s
        self.succeeded = succeeded


class Provider(Protocol):
    def invoke(self, tier: TierConfig, ctx: RequestContext) -> InvokeResult: ...
