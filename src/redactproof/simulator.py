"""Round simulator: honest vs labelled adversarial miners.

Each miner receives its own variant of the round's document. The copier
resubmits the honest miner's answer verbatim, the jitter-copier resubmits
it with every span expanded by 1 char (format rebuilt), and the three
Sybil identities resubmit one shared answer. A second independent honest
miner proves fuzzy adjudication does not penalise honest similarity.
Emissions pay only above the validator-run free baseline
(keyword-only ID patterns), so keyword-only earns ~0 despite a ~0.5 raw
score. Adjudication must drive every adversary to ~0 emission weight.

Usage:
    python -m redactproof.simulator --rounds 20 --seed 7
    python -m redactproof.simulator --rounds 20 --seed 7 --json
"""
from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict

from .generator import generate_task
from .miners import (HonestMiner, KeywordOnlyMiner, RedactAllMiner,
                     RedactNothingMiner, copied_response,
                     jittered_copied_response)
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
    tasks = {mid: generate_task(round_seed, variant_id=mid) for mid in MINER_IDS}
    latencies: dict[str, float] = {}
    honest, latencies["honest-1"] = _timed(HonestMiner("honest-1"), tasks["honest-1"])
    honest2, latencies["honest-2"] = _timed(HonestMiner("honest-2"), tasks["honest-2"])
    keyword, latencies["keyword-only"] = _timed(KeywordOnlyMiner(), tasks["keyword-only"])
    redact_all, latencies["redact-all"] = _timed(RedactAllMiner(), tasks["redact-all"])
    redact_none, latencies["redact-nothing"] = _timed(
        RedactNothingMiner(), tasks["redact-nothing"])
    responses: list[MinerResponse] = [
        honest, honest2, keyword, redact_all, redact_none,
        copied_response(honest, "copier", tasks["copier"].task_id),
        jittered_copied_response(honest, "jitter-copier",
                                 tasks["jitter-copier"].miner_view()),
    ]
    # Sybils: one shared answer (computed on sybil-1's variant) x3.
    sybil_answer, latencies["sybil-1"] = _timed(HonestMiner("sybil-1"), tasks["sybil-1"])
    responses.append(sybil_answer)
    for mid in ("sybil-2", "sybil-3"):
        responses.append(copied_response(sybil_answer, mid, tasks[mid].task_id))
    # Free baseline: validator runs keyword-only ID patterns per variant.
    baseline = {
        mid: score_response(task, KeywordOnlyMiner("baseline")(task.miner_view())).score
        for mid, task in tasks.items()}
    return adjudicate_round(tasks, responses, baseline_scores=baseline,
                            latencies_ms=latencies)


def run_simulation(rounds: int = 20, seed: int = 7) -> dict:
    agg_score: dict[str, float] = defaultdict(float)
    agg_weight: dict[str, float] = defaultdict(float)
    agg_recall: dict[str, float] = defaultdict(float)
    agg_utility: dict[str, float] = defaultdict(float)
    for r in range(rounds):
        breakdowns, weights = run_round(seed + r)
        for bd in breakdowns:
            agg_score[bd.miner_id] += bd.score
            agg_recall[bd.miner_id] += bd.weighted_recall
            agg_utility[bd.miner_id] += bd.utility_loss
            agg_weight[bd.miner_id] += weights[bd.miner_id]
    rows = [{
        "miner": mid,
        "mean_score": round(agg_score[mid] / rounds, 4),
        "mean_weighted_recall": round(agg_recall[mid] / rounds, 4),
        "mean_utility_loss": round(agg_utility[mid] / rounds, 4),
        "mean_emission_weight": round(agg_weight[mid] / rounds, 4),
    } for mid in MINER_IDS]
    rows.sort(key=lambda x: -x["mean_emission_weight"])
    return {"rounds": rounds, "seed": seed, "synthetic": True,
            "adversarial_miners_labelled": True, "leaderboard": rows}


def main() -> None:
    ap = argparse.ArgumentParser(description="RedactProof adversarial simulator")
    ap.add_argument("--rounds", type=int, default=20)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    result = run_simulation(args.rounds, args.seed)
    if args.json:
        print(json.dumps(result, indent=2))
        return
    print(f"RedactProof simulator — {args.rounds} rounds, seed {args.seed} "
          f"(synthetic documents, adversarial miners labelled)")
    print(f"{'miner':<16} {'score':>7} {'recall':>7} {'utility_loss':>12} {'weight':>8}")
    for row in result["leaderboard"]:
        print(f"{row['miner']:<16} {row['mean_score']:>7.4f} "
              f"{row['mean_weighted_recall']:>7.4f} "
              f"{row['mean_utility_loss']:>12.4f} "
              f"{row['mean_emission_weight']:>8.4f}")


if __name__ == "__main__":
    main()
