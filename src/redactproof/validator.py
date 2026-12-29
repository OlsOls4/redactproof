"""Validator process (offline prototype).

One round: generate a per-miner variant -> collect commitments -> collect
reveals -> verify commitments -> adjudicate -> emission weights.

In-process miners are used here; the testnet wave replaces ``query_miner``
with hotkey-signed HTTP to miner axons and ``publish_weights`` with
bittensor 11 ``SetWeights`` via the proxy relay (see spike notes in the
hackathon workspace). Scoring/adjudication code does not change.
"""
from __future__ import annotations

import argparse
import json
import secrets
import time
from typing import Callable

from .generator import generate_task
from .miners import HonestMiner, KeywordOnlyMiner, RedactAllMiner
from .protocol import commitment, verify_commitment
from .scoring import adjudicate_round, score_response
from .types import MinerResponse, TaskView

MinerFn = Callable[[TaskView], MinerResponse]


def run_validator_round(round_seed: int, miners: dict[str, MinerFn]) -> dict:
    tasks = {mid: generate_task(round_seed, variant_id=mid) for mid in miners}
    # Commit phase: miners commit to a hash before any reveal is visible.
    pending: dict[str, tuple[MinerResponse, str, str]] = {}
    latencies: dict[str, float] = {}
    for mid, fn in miners.items():
        start = time.perf_counter()
        resp = fn(tasks[mid].miner_view())
        latencies[mid] = (time.perf_counter() - start) * 1000.0
        salt = secrets.token_hex(8)
        pending[mid] = (resp, salt, commitment(resp, salt))
    # Reveal phase: verify, then adjudicate.
    responses = []
    for mid, (resp, salt, expected) in pending.items():
        if not verify_commitment(resp, salt, expected):
            resp = MinerResponse(mid, resp.task_id, "", ())
        responses.append(resp)
    # Free baseline per variant: emissions pay only above keyword-only
    # ID-pattern redaction, which anyone can run for free.
    baseline = {
        mid: score_response(task, KeywordOnlyMiner("baseline")(task.miner_view())).score
        for mid, task in tasks.items()}
    breakdowns, weights = adjudicate_round(
        tasks, responses, baseline_scores=baseline, latencies_ms=latencies)
    return {
        "round_seed": round_seed,
        "doc_type": next(iter(tasks.values())).doc_type,
        "synthetic": True,
        "weights": {k: round(v, 6) for k, v in weights.items()},
        "breakdowns": [bd.to_dict() for bd in breakdowns],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="RedactProof validator (offline)")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    miners: dict[str, MinerFn] = {
        "honest-1": HonestMiner("honest-1"),
        "keyword-only": KeywordOnlyMiner(),
        "redact-all": RedactAllMiner(),
    }
    print(json.dumps(run_validator_round(args.seed, miners), indent=2))


if __name__ == "__main__":
    main()
