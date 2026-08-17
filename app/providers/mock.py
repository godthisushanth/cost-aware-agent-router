"""Simulated provider so the router runs end-to-end with no API keys.

`invoke()` doesn't call any real model -- it simulates latency and a
success/failure outcome weighted by the tier's `assumed_error_rate`, purely
so the demo and API can be exercised without network access or credentials.
Swap in a real `Provider` implementation (see providers/base.py) to actually
call models.
"""

from __future__ import annotations

import random
import time

from app.providers.base import InvokeResult
from app.schemas import RequestContext, TierConfig


class MockProvider:
    def __init__(self, seed: int | None = None):
        self._rng = random.Random(seed)

    def invoke(self, tier: TierConfig, ctx: RequestContext) -> InvokeResult:
        # Simulated latency: local tiers are fast (on-device), cloud tiers
        # slower and more variable (network + bigger model).
        base_latency = 0.15 if tier.local else 0.6 + tier.capability_score * 0.8
        latency = max(0.02, self._rng.gauss(base_latency, base_latency * 0.2))

        succeeded = self._rng.random() >= tier.assumed_error_rate
        output_text = (
            f"[mock output from '{tier.name}'] {'ok' if succeeded else 'LOW-CONFIDENCE/likely wrong'} "
            f"response to: {ctx.text[:60]!r}"
        )
        return InvokeResult(output_text=output_text, latency_s=latency, succeeded=succeeded)

    def sleep_for_realism(self, result: InvokeResult) -> None:
        """Optional: actually sleep for the simulated latency. Not called by
        default in tests/demo so runs stay fast; available for a live demo."""
        time.sleep(result.latency_s)
