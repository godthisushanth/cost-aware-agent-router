"""SQLite-backed spend ledger and outcome log.

Two tables:
  - spend_events(budget_id, ts, amount, tier)   -- every routed request's cost
  - outcomes(intent_category, tier, was_wrong, ts) -- reported/seeded outcomes,
    used to estimate P(wrong | category, tier) for the cost-of-error policy.

No ORM, no external DB dependency -- sqlite3 is stdlib and this is a
single-process demo/prototype (see README "Not doing now").
"""

from __future__ import annotations

import csv
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS spend_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    budget_id TEXT NOT NULL,
    ts REAL NOT NULL,
    amount REAL NOT NULL,
    tier TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outcomes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    intent_category TEXT NOT NULL,
    tier TEXT NOT NULL,
    was_wrong INTEGER NOT NULL,
    ts REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_spend_budget_ts ON spend_events(budget_id, ts);
CREATE INDEX IF NOT EXISTS idx_outcomes_cat_tier ON outcomes(intent_category, tier);
"""

# Laplace/Bayesian smoothing strength: total pseudo-count blended in from the
# tier's prior error rate. Small at low sample sizes (estimate stays close to
# the prior), washed out once real outcome data accumulates.
SMOOTHING_ALPHA = 8.0


class Ledger:
    def __init__(self, db_path: str = ":memory:"):
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    # -- spend -------------------------------------------------------------

    def record_spend(self, budget_id: str, amount: float, tier: str, ts: float | None = None) -> None:
        ts = ts if ts is not None else time.time()
        self._conn.execute(
            "INSERT INTO spend_events (budget_id, ts, amount, tier) VALUES (?, ?, ?, ?)",
            (budget_id, ts, amount, tier),
        )
        self._conn.commit()

    def clear_spend(self, budget_id: str) -> None:
        """Wipe recorded spend for one budget_id (e.g. an interactive demo's
        'reset' button). Outcome history is left untouched -- that's learned
        knowledge, not a per-period counter.
        """
        self._conn.execute("DELETE FROM spend_events WHERE budget_id = ?", (budget_id,))
        self._conn.commit()

    def spend_in_period(self, budget_id: str, period_start: float, period_end: float) -> float:
        row = self._conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM spend_events "
            "WHERE budget_id = ? AND ts >= ? AND ts < ?",
            (budget_id, period_start, period_end),
        ).fetchone()
        return float(row[0])

    # -- outcomes ------------------------------------------------------------

    def record_outcome(self, intent_category: str, tier: str, was_wrong: bool, ts: float | None = None) -> None:
        ts = ts if ts is not None else time.time()
        self._conn.execute(
            "INSERT INTO outcomes (intent_category, tier, was_wrong, ts) VALUES (?, ?, ?, ?)",
            (intent_category, tier, int(was_wrong), ts),
        )
        self._conn.commit()

    def seed_outcomes_from_csv(self, path: str | Path) -> int:
        """Bulk-load historical outcomes, e.g. data/cost_of_error_outcomes.csv."""
        n = 0
        with open(path, newline="") as f:
            for row in csv.DictReader(f):
                self._conn.execute(
                    "INSERT INTO outcomes (intent_category, tier, was_wrong, ts) VALUES (?, ?, ?, ?)",
                    (row["intent_category"], row["tier"], int(row["was_wrong"]), float(row["timestamp"])),
                )
                n += 1
        self._conn.commit()
        return n

    def count_outcomes_for_category(self, intent_category: str) -> int:
        """Total recorded outcomes for a category, across all tiers."""
        row = self._conn.execute(
            "SELECT COUNT(*) FROM outcomes WHERE intent_category = ?",
            (intent_category,),
        ).fetchone()
        return int(row[0])

    def p_wrong(self, intent_category: str, tier: str, prior: float) -> float:
        """Smoothed estimate of P(wrong | category, tier).

        Blends the tier's prior error rate with observed outcomes for this
        exact category+tier pair. With few/no observations the estimate stays
        close to `prior`; with many observations it converges to the
        empirical frequency.
        """
        row = self._conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(was_wrong), 0) FROM outcomes "
            "WHERE intent_category = ? AND tier = ?",
            (intent_category, tier),
        ).fetchone()
        total, wrong = row[0], row[1]
        prior_wrong = SMOOTHING_ALPHA * prior
        return (wrong + prior_wrong) / (total + SMOOTHING_ALPHA)

    def close(self) -> None:
        self._conn.close()
