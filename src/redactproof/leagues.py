"""Difficulty leagues: structured / narrative / assured tiers.

Buyers do not buy one undifferentiated redaction quality: a tabular
disclosure log, a narrative legal letter and an assured (terse,
abbreviated, OCR-ish notes under a strict leak gate) document are
different products at different prices. The subnet mirrors that:

- Each tier is a generator layout family — structured = tabular/form
  layout, narrative = letter layout, assured = terse/OCR-ish layout —
  across all four document types, so a tier is a difficulty league,
  not a single template.
- Emissions are split by tier share (assured hardest, largest share),
  renormalised over the tiers actually contested in a round.
- Reputation (EMA excess, newcomer ramp, absence decay) is tracked
  per hotkey *per tier*, with a leaderboard per tier: a specialist
  that is excellent on assured documents out-earns a generalist in
  that league even if it does nothing elsewhere, and cannot spend
  structured-tier reputation in the assured league.
- The assured tier adds a stricter direct-identifier leak gate
  (``max_direct_leak``): above it, excess counts as 0 in that tier —
  assured buyers are paying for the leak rate, not the average.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .reputation import ReputationBook

# tier -> generator layout, emission share, strictest direct-leak gate
TIERS: dict[str, dict] = {
    "structured": {"layout": 1, "share": 0.20, "max_direct_leak": 0.35},
    "narrative": {"layout": 0, "share": 0.35, "max_direct_leak": 0.35},
    "assured": {"layout": 2, "share": 0.45, "max_direct_leak": 0.10},
}
TIER_NAMES = tuple(TIERS)


def tier_layout(tier: str) -> int:
    return TIERS[tier]["layout"]


def gated_excess(tier: str, excess: float, direct_leak_rate: float) -> float:
    """Tier leak gate: assured excess is void above its leak ceiling."""
    if direct_leak_rate > TIERS[tier]["max_direct_leak"]:
        return 0.0
    return max(0.0, excess)


@dataclass
class LeagueBook:
    """Per-tier EMA reputation + tier-weighted emission combination."""

    books: dict[str, ReputationBook] = field(
        default_factory=lambda: {t: ReputationBook() for t in TIERS})

    def update_tier(self, tier: str, excess_by_hotkey: dict[str, float],
                    present: set[str] | None = None) -> dict[str, float]:
        return self.books[tier].update(excess_by_hotkey, present=present)

    def tier_weights(self, tier: str) -> dict[str, float]:
        return self.books[tier].weights()

    def combined_weights(self, tiers_present: set[str] | None = None
                         ) -> dict[str, float]:
        """Tier-share-weighted emissions across contested tiers.

        A tier with no positive reputation weight contributes nothing
        and its share is redistributed over the other contested tiers
        (shares renormalise), so emissions always sum to 1 when anyone
        has earned anything.
        """
        tiers = [t for t in TIERS
                 if tiers_present is None or t in tiers_present]
        per_tier = {t: self.tier_weights(t) for t in tiers}
        live = [t for t in tiers if sum(per_tier[t].values()) > 0]
        share_total = sum(TIERS[t]["share"] for t in live)
        combined: dict[str, float] = {}
        for t in live:
            share = TIERS[t]["share"] / share_total
            for hotkey, w in per_tier[t].items():
                combined[hotkey] = combined.get(hotkey, 0.0) + share * w
        return combined

    def leaderboards(self) -> dict[str, list[dict]]:
        return {t: self.books[t].leaderboard() for t in TIERS}
