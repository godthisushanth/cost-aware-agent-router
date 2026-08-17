"""Loads the model tier registry from data/tiers.yaml."""

from __future__ import annotations

from pathlib import Path

import yaml

from app.schemas import TierConfig

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
TIERS_PATH = DATA_DIR / "tiers.yaml"


def load_tiers(path: Path = TIERS_PATH) -> list[TierConfig]:
    raw = yaml.safe_load(path.read_text())
    return [TierConfig(**t) for t in raw["tiers"]]


class TierRegistry:
    """In-memory registry of available tiers, keyed by name."""

    def __init__(self, tiers: list[TierConfig] | None = None):
        self._tiers = {t.name: t for t in (tiers or load_tiers())}

    def all(self) -> list[TierConfig]:
        return list(self._tiers.values())

    def get(self, name: str) -> TierConfig:
        return self._tiers[name]

    def local_tiers(self) -> list[TierConfig]:
        return [t for t in self._tiers.values() if t.local]

    def cheapest_cloud_tier(self) -> TierConfig | None:
        cloud = [t for t in self._tiers.values() if not t.local]
        if not cloud:
            return None
        return min(cloud, key=lambda t: t.cost_per_1k_input + t.cost_per_1k_output)

    def cheapest_tier(self) -> TierConfig:
        return min(self._tiers.values(), key=lambda t: t.cost_per_1k_input + t.cost_per_1k_output)
