"""Validator process (offline prototype).

One round: generate a per-miner variant in a difficulty tier ->
collect hash commitments inside a commit window -> close the window
-> collect reveals -> verify against commitments -> adjudicate ->
emission weights.

Timing here is *simulated* (a fake clock drives the same
``CommitRevealCoordinator`` state machine the live validator drives
with real HTTP receipt timestamps): offline mode proves the state
machine and hash binding, not a network guarantee. The live protocol
(``live_validator`` + ``miner_server`` /commit + /reveal) enforces the
same windows on the wire.
"""
from __future__ import annotations

import argparse
import json
import secrets
import time
from typing import Callable

from .generator import generate_task
from .leagues import TIER_NAMES
from .miners import HonestMiner, KeywordOnlyMiner, RedactAllMiner
from .protocol import CommitRevealCoordinator, commitment
from .scoring import adjudicate_round, score_response
from .types import MinerResponse, TaskView

MinerFn = Callable[[TaskView], MinerResponse]


def run_validator_round(round_seed: int, miners: dict[str, MinerFn],
                        tier: str | None = None) -> dict:
    tier = tier or TIER_NAMES[round_seed % len(TIER_NAMES)]
    tasks = {mid: generate_task(round_seed, variant_id=mid, tier=tier)
             for mid in miners}
    # Simulated clock: commits at t=1 (window 0..5), reveals at t=6.
    coordinator = CommitRevealCoordinator(
        commit_window=5.0, reveal_window=15.0, started_at=0.0)
    pending: dict[str, tuple[MinerResponse, str]] = {}
    latencies: dict[str, float] = {}
    for mid, fn in miners.items():
        start = time.perf_counter()
        resp = fn(tasks[mid].miner_view())
        latencies[mid] = (time.perf_counter() - start) * 1000.0
        salt = secrets.token_hex(16)
        pending[mid] = (resp, salt)
        coordinator.commit(mid, resp.task_id, commitment(resp, salt),
                           now=1.0)
    responses = []
    for mid, (resp, salt) in pending.items():
        rec = coordinator.reveal(resp, salt, now=6.0)
        if rec is None or not rec.reveal_valid:
            resp = MinerResponse(mid, resp.task_id, "", ())
        responses.append(resp)
    # Free baseline per variant: emissions pay only above keyword-only
    # ID-pattern redaction, which anyone can run for free.
    baseline = {
        mid: score_response(task, KeywordOnlyMiner("baseline")(
            task.miner_view())).score
        for mid, task in tasks.items()}
    breakdowns, weights = adjudicate_round(
        tasks, responses, baseline_scores=baseline, latencies_ms=latencies)
    return {
        "round_seed": round_seed,
        "doc_type": next(iter(tasks.values())).doc_type,
        "tier": tier,
        "synthetic": True,
        "timing": "simulated (offline); live protocol enforces on wire",
        "commit_reveal": coordinator.summary(),
        "weights": {k: round(v, 6) for k, v in weights.items()},
        "breakdowns": [bd.to_dict() for bd in breakdowns],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="RedactProof validator (offline)")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--tier", choices=TIER_NAMES, default=None)
    args = ap.parse_args()
    miners: dict[str, MinerFn] = {
        "honest-1": HonestMiner("honest-1"),
        "keyword-only": KeywordOnlyMiner(),
        "redact-all": RedactAllMiner(),
    }
    print(json.dumps(run_validator_round(args.seed, miners, args.tier),
                     indent=2))


if __name__ == "__main__":
    main()
