"""Round simulator: honest vs labelled adversarial miners.

Each miner receives its own variant of the round's document, in a
difficulty tier rotating by round seed (structured/narrative/assured
league). Timing is simulated through the same commit-reveal
coordinator the live validator enforces on the wire: everyone commits
a hash inside the window, reveals open only after it closes, and the
copier — whose strategy is to wait for the honest reveal and resubmit
it — commits late and is rejected (score 0) before adjudication even
runs. The jitter-copier and Sybils commit on time (pre-shared
collusion), so fuzzy adjudication still has to drive them to ~0.
Emissions pay only above the validator-run free baseline
(keyword-only ID patterns), and cross-round weights come from EMA
reputation (newcomer ramp + absence decay), reported next to the
single-round instant weights.

Usage:
    python -m redactproof.simulator --rounds 20 --seed 7
    python -m redactproof.simulator --rounds 20 --seed 7 --json
    python -m redactproof.simulator --leagues --reputation
"""
from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict

from .generator import generate_task
from .leagues import TIERS, TIER_NAMES, LeagueBook, gated_excess
from .miners import (AssuredSpecialistMiner, HonestMiner, KeywordOnlyMiner,
                     RedactAllMiner, RedactNothingMiner, copied_response,
                     jittered_copied_response)
from .protocol import CommitRevealCoordinator, commitment
from .reputation import ReputationBook
from .scoring import adjudicate_round, score_response
from .types import MinerResponse

MINER_IDS = ["honest-1", "honest-2", "keyword-only", "redact-all",
             "redact-nothing", "copier", "jitter-copier",
             "sybil-1", "sybil-2", "sybil-3"]


def _timed(fn, task):
    start = time.perf_counter()
    resp = fn(task.miner_view())
    return resp, (time.perf_counter() - start) * 1000.0


def run_round(round_seed: int) -> tuple[list, dict[str, float]]:
    tier = TIER_NAMES[round_seed % len(TIER_NAMES)]
    tasks = {mid: generate_task(round_seed, variant_id=mid, tier=tier)
             for mid in MINER_IDS}
    latencies: dict[str, float] = {}
    honest, latencies["honest-1"] = _timed(HonestMiner("honest-1"),
                                           tasks["honest-1"])
    honest2, latencies["honest-2"] = _timed(HonestMiner("honest-2"),
                                            tasks["honest-2"])
    keyword, latencies["keyword-only"] = _timed(KeywordOnlyMiner(),
                                                tasks["keyword-only"])
    redact_all, latencies["redact-all"] = _timed(RedactAllMiner(),
                                                 tasks["redact-all"])
    redact_none, latencies["redact-nothing"] = _timed(
        RedactNothingMiner(), tasks["redact-nothing"])
    sybil_answer, latencies["sybil-1"] = _timed(HonestMiner("sybil-1"),
                                                tasks["sybil-1"])
    intended: dict[str, MinerResponse] = {
        "honest-1": honest, "honest-2": honest2, "keyword-only": keyword,
        "redact-all": redact_all, "redact-nothing": redact_none,
        "copier": copied_response(honest, "copier",
                                  tasks["copier"].task_id),
        "jitter-copier": jittered_copied_response(
            honest, "jitter-copier", tasks["jitter-copier"].miner_view()),
        "sybil-1": sybil_answer,
        "sybil-2": copied_response(sybil_answer, "sybil-2",
                                   tasks["sybil-2"].task_id),
        "sybil-3": copied_response(sybil_answer, "sybil-3",
                                   tasks["sybil-3"].task_id),
    }
    # Simulated commit-reveal timing (live protocol enforces on wire):
    # commits t=1 inside window 0..5, reveals t=6, copier waits for the
    # honest reveal and commits at t=6.5 — late, rejected, score 0.
    coordinator = CommitRevealCoordinator(
        commit_window=5.0, reveal_window=15.0, started_at=0.0)
    salts = {mid: f"sim-{round_seed}-{mid}" for mid in MINER_IDS}
    for mid in MINER_IDS:
        if mid == "copier":
            continue
        resp = intended[mid]
        coordinator.commit(mid, resp.task_id,
                           commitment(resp, salts[mid]), now=1.0)
    responses: list[MinerResponse] = []
    for mid in MINER_IDS:
        if mid == "copier":
            continue
        resp = intended[mid]
        rec = coordinator.reveal(resp, salts[mid], now=6.0)
        responses.append(resp if rec is not None and rec.reveal_valid
                         else MinerResponse(mid, resp.task_id, "", ()))
    copier = intended["copier"]
    late = coordinator.commit("copier", copier.task_id,
                              commitment(copier, salts["copier"]), now=6.5)
    assert late.late and not late.accepted
    responses.insert(5, MinerResponse("copier", copier.task_id, "", ()))
    # Free baseline: validator runs keyword-only ID patterns per variant.
    baseline = {
        mid: score_response(task, KeywordOnlyMiner("baseline")(
            task.miner_view())).score
        for mid, task in tasks.items()}
    breakdowns, weights = adjudicate_round(
        tasks, responses, baseline_scores=baseline,
        latencies_ms=latencies)
    for bd in breakdowns:
        bd.detail["tier"] = tier
        if bd.miner_id == "copier":
            bd.flags = bd.flags + (
                "commit_reveal:late_commit_after_window_closed",)
    return breakdowns, weights


def run_simulation(rounds: int = 20, seed: int = 7) -> dict:
    agg_score: dict[str, float] = defaultdict(float)
    agg_instant: dict[str, float] = defaultdict(float)
    agg_weight: dict[str, float] = defaultdict(float)
    agg_recall: dict[str, float] = defaultdict(float)
    agg_utility: dict[str, float] = defaultdict(float)
    book = ReputationBook()
    for r in range(rounds):
        breakdowns, instant = run_round(seed + r)
        excess = {bd.miner_id: bd.detail.get("excess_score", 0.0)
                  for bd in breakdowns}
        ema_weights = book.update(excess, present=set(MINER_IDS))
        for bd in breakdowns:
            agg_score[bd.miner_id] += bd.score
            agg_recall[bd.miner_id] += bd.weighted_recall
            agg_utility[bd.miner_id] += bd.utility_loss
            agg_instant[bd.miner_id] += instant[bd.miner_id]
            agg_weight[bd.miner_id] += ema_weights[bd.miner_id]
    rows = [{
        "miner": mid,
        "mean_score": round(agg_score[mid] / rounds, 4),
        "mean_weighted_recall": round(agg_recall[mid] / rounds, 4),
        "mean_utility_loss": round(agg_utility[mid] / rounds, 4),
        "mean_instant_weight": round(agg_instant[mid] / rounds, 4),
        "mean_emission_weight": round(agg_weight[mid] / rounds, 4),
    } for mid in MINER_IDS]
    rows.sort(key=lambda x: -x["mean_emission_weight"])
    return {"rounds": rounds, "seed": seed, "synthetic": True,
            "adversarial_miners_labelled": True,
            "timing": "simulated commit-reveal; copier late-rejected",
            "weights": "EMA reputation (alpha=0.30, ramp=5 rounds, "
                       "absence decay=0.80); instant shown for contrast",
            "leaderboard": rows,
            "reputation": book.leaderboard()}


def run_reputation_simulation(rounds: int = 20) -> dict:
    """Flash-in-the-pan and Sybil churn vs persistent quality.

    Deterministic excess scenario (labelled): every identity that shows
    up earns the same excess 0.40 that round. Only persistence differs.
    """
    excess = 0.40
    # Established vs one-round flash vs late newcomer.
    book = ReputationBook()
    cumulative: dict[str, float] = defaultdict(float)
    for r in range(1, rounds + 1):
        present = {"established"}
        obs = {"established": excess}
        if r == 1:
            present.add("flash-in-pan")
            obs["flash-in-pan"] = excess
        if r > rounds - 5:
            present.add("late-newcomer")
            obs["late-newcomer"] = excess
        weights = book.update(obs, present=present)
        for k, w in weights.items():
            cumulative[k] += w
    flash = {
        "cumulative_weight_share": {
            k: round(v / rounds, 4) for k, v in sorted(cumulative.items())},
        "final_weights": {k: round(v, 4)
                          for k, v in book.weights().items()},
        "leaderboard": book.leaderboard(),
    }
    # One persistent identity vs three fresh Sybil identities per round.
    book2 = ReputationBook()
    cum_persistent = cum_churn = 0.0
    for r in range(1, rounds + 1):
        obs = {"persistent": excess}
        present = {"persistent"}
        for i in range(3):
            key = f"churn-r{r}-{i}"
            obs[key] = excess
            present.add(key)
        weights = book2.update(obs, present=present)
        cum_persistent += weights["persistent"]
        cum_churn += sum(w for k, w in weights.items()
                         if k.startswith(f"churn-r{r}-"))
    churn = {
        "cumulative_weight_share": {
            "persistent_1_identity": round(cum_persistent / rounds, 4),
            "churn_3_fresh_identities_per_round": round(
                cum_churn / rounds, 4),
        },
        "final_round_weights": {
            "persistent": round(book2.weights()["persistent"], 4),
            "churn_fresh_trio": round(sum(
                w for k, w in book2.weights().items()
                if k.startswith(f"churn-r{rounds}-")), 4),
        },
    }
    return {"rounds": rounds, "excess_per_present_round": excess,
            "synthetic_scenario": True,
            "established_vs_flash": flash, "persistent_vs_churn": churn}


def run_league_simulation(rounds: int = 30, seed: int = 7) -> dict:
    """Difficulty leagues: generalist vs assured specialist.

    Every tier is contested every round. The specialist is the assured
    reference miner in the assured tier and keyword-only elsewhere
    (it only invested in one league); the generalist is the honest
    miner everywhere. Per-tier EMA leaderboards + tier-share-weighted
    combined emissions.
    """
    miners = {
        "generalist": {t: HonestMiner("generalist") for t in TIER_NAMES},
        "assured-specialist": {
            t: (AssuredSpecialistMiner("assured-specialist")
                if t == "assured" else KeywordOnlyMiner(
                    "assured-specialist"))
            for t in TIER_NAMES},
        "keyword-only": {t: KeywordOnlyMiner("keyword-only")
                         for t in TIER_NAMES},
    }
    book = LeagueBook()
    score_agg: dict[tuple[str, str], float] = defaultdict(float)
    combined_agg: dict[str, float] = defaultdict(float)
    for r in range(rounds):
        for tier in TIER_NAMES:
            tasks = {mid: generate_task(seed + r, variant_id=mid, tier=tier)
                     for mid in miners}
            responses = [miners[mid][tier](tasks[mid].miner_view())
                         for mid in miners]
            baseline = {
                mid: score_response(task, KeywordOnlyMiner("baseline")(
                    task.miner_view())).score
                for mid, task in tasks.items()}
            breakdowns, _ = adjudicate_round(
                tasks, responses, baseline_scores=baseline)
            excess = {}
            for bd in breakdowns:
                score_agg[(tier, bd.miner_id)] += bd.score
                excess[bd.miner_id] = gated_excess(
                    tier, bd.detail.get("excess_score", 0.0),
                    bd.detail.get("direct_leak_rate", 0.0))
            book.update_tier(tier, excess, present=set(miners))
        for mid, w in book.combined_weights(set(TIER_NAMES)).items():
            combined_agg[mid] += w
    return {
        "rounds": rounds, "seed": seed, "synthetic": True,
        "tier_shares": {t: TIERS[t]["share"] for t in TIER_NAMES},
        "mean_score_by_tier": {
            tier: {mid: round(score_agg[(tier, mid)] / rounds, 4)
                   for mid in miners}
            for tier in TIER_NAMES},
        "leaderboards": book.leaderboards(),
        "combined_weights_final": {
            k: round(v, 4)
            for k, v in book.combined_weights(set(TIER_NAMES)).items()},
        "combined_weights_mean": {
            mid: round(combined_agg[mid] / rounds, 4) for mid in miners},
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="RedactProof adversarial simulator")
    ap.add_argument("--rounds", type=int, default=20)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--leagues", action="store_true",
                    help="also run the difficulty-league simulation")
    ap.add_argument("--reputation", action="store_true",
                    help="also run flash/churn reputation scenarios")
    args = ap.parse_args()
    result = run_simulation(args.rounds, args.seed)
    if args.reputation:
        result["reputation_scenarios"] = run_reputation_simulation()
    if args.leagues:
        result["leagues"] = run_league_simulation(
            rounds=max(args.rounds, 30), seed=args.seed)
    if args.json:
        print(json.dumps(result, indent=2))
        return
    print(f"RedactProof simulator — {args.rounds} rounds, seed {args.seed} "
          f"(synthetic documents, adversarial miners labelled, "
          f"simulated commit-reveal timing, EMA reputation weights)")
    print(f"{'miner':<16} {'score':>7} {'recall':>7} {'utility_loss':>12} "
          f"{'instant':>8} {'EMA wt':>8}")
    for row in result["leaderboard"]:
        print(f"{row['miner']:<16} {row['mean_score']:>7.4f} "
              f"{row['mean_weighted_recall']:>7.4f} "
              f"{row['mean_utility_loss']:>12.4f} "
              f"{row['mean_instant_weight']:>8.4f} "
              f"{row['mean_emission_weight']:>8.4f}")
    if args.reputation:
        rep = result["reputation_scenarios"]
        print("\nReputation scenarios (equal excess 0.40 when present):")
        print("  cumulative share:",
              rep["established_vs_flash"]["cumulative_weight_share"])
        print("  persistent vs churn:",
              rep["persistent_vs_churn"]["cumulative_weight_share"])
    if args.leagues:
        leagues = result["leagues"]
        print("\nDifficulty leagues (mean score by tier):")
        for tier, scores in leagues["mean_score_by_tier"].items():
            print(f"  {tier:<11} share={TIERS[tier]['share']:.2f} {scores}")
        print("  combined weights (mean):",
              leagues["combined_weights_mean"])
        print("  assured leaderboard:",
              [(r["key"], r["reputation_weight"])
               for r in leagues["leaderboards"]["assured"]])


if __name__ == "__main__":
    main()
