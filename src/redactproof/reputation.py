"""Cross-round EMA reputation: emissions follow sustained quality.

One good round should not mint a miner, and a fresh hotkey should not
be able to harvest a full share and churn. Each hotkey carries an
exponential moving average of its per-round *excess over the free
baseline* (the same excess the single-round weights square):

- present: ``ema = (1-alpha)*ema + alpha*excess`` (first round seeds
  the EMA at that round's excess);
- absent: ``ema *= absence_decay`` per missed round, so reputation
  evaporates instead of banking forever;
- newcomer ramp: reputation excess is multiplied by
  ``min(1, rounds_seen / ramp_rounds)`` — a first-round hotkey counts
  at 1/ramp of its EMA, full weight only after ``ramp_rounds``
  scored rounds. Sybil churn (new identity every round) therefore
  restarts the ramp every round and earns a fraction of what the same
  answer earns under one persistent hotkey;
- weights: ``weight ∝ reputation_excess^2``, matching the single-round
  exponent, so a flash-in-the-pan (one great round, then gone) is
  diluted by both the ramp and absence decay.
"""
from __future__ import annotations

from dataclasses import dataclass, field

ALPHA = 0.30
ABSENCE_DECAY = 0.80
RAMP_ROUNDS = 5


@dataclass
class HotkeyReputation:
    ema_excess: float = 0.0
    rounds_seen: int = 0
    absent_streak: int = 0
    last_excess: float = 0.0

    def ramp(self, ramp_rounds: int = RAMP_ROUNDS) -> float:
        return min(1.0, self.rounds_seen / ramp_rounds) if ramp_rounds else 1.0

    def reputation_excess(self, ramp_rounds: int = RAMP_ROUNDS) -> float:
        return max(0.0, self.ema_excess) * self.ramp(ramp_rounds)

    def to_dict(self, ramp_rounds: int = RAMP_ROUNDS) -> dict:
        return {
            "ema_excess": round(self.ema_excess, 6),
            "rounds_seen": self.rounds_seen,
            "absent_streak": self.absent_streak,
            "last_excess": round(self.last_excess, 6),
            "ramp": round(self.ramp(ramp_rounds), 4),
            "reputation_excess": round(
                self.reputation_excess(ramp_rounds), 6),
        }


@dataclass
class ReputationBook:
    """EMA reputation for a set of hotkeys (or hotkey:tier keys)."""

    alpha: float = ALPHA
    absence_decay: float = ABSENCE_DECAY
    ramp_rounds: int = RAMP_ROUNDS
    state: dict[str, HotkeyReputation] = field(default_factory=dict)
    round_index: int = 0
    last_present: set[str] = field(default_factory=set)

    def update(self, excess_by_key: dict[str, float],
               present: set[str] | None = None) -> dict[str, float]:
        """Fold one round in and return reputation weights.

        ``excess_by_key`` is this round's baseline-beating excess per
        key; keys known to the book but absent from ``present``
        (default: the excess keys) decay. A present key with no excess
        entry counts as excess 0 (scored, earned nothing) — different
        from absent only in that its ramp advances.
        """
        self.round_index += 1
        present = set(excess_by_key) if present is None else set(present)
        self.last_present = present
        for key in present:
            excess = max(0.0, excess_by_key.get(key, 0.0))
            rep = self.state.setdefault(key, HotkeyReputation())
            if rep.rounds_seen == 0:
                rep.ema_excess = excess
            else:
                rep.ema_excess = ((1 - self.alpha) * rep.ema_excess
                                  + self.alpha * excess)
            rep.rounds_seen += 1
            rep.absent_streak = 0
            rep.last_excess = excess
        for key, rep in self.state.items():
            if key not in present:
                rep.ema_excess *= self.absence_decay
                rep.absent_streak += 1
        return self.weights(present)

    def weights(self, keys: set[str] | None = None) -> dict[str, float]:
        # Emissions go only to miners present in the latest round;
        # absent reputation decays but does not earn while away.
        if keys is None:
            keys = self.last_present or set(self.state)
        raw = {k: (self.state[k].reputation_excess(self.ramp_rounds) ** 2
                   if k in self.state else 0.0) for k in keys}
        total = sum(raw.values())
        return {k: (v / total if total > 0 else 0.0)
                for k, v in raw.items()}

    def leaderboard(self) -> list[dict]:
        weights = self.weights()
        rows = [{"key": k, **rep.to_dict(self.ramp_rounds),
                 "reputation_weight": round(weights.get(k, 0.0), 6)}
                for k, rep in self.state.items()]
        rows.sort(key=lambda r: -r["reputation_weight"])
        return rows
