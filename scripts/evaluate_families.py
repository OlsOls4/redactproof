"""Held-out family generalisation eval (arms-race measurement).

Scores the shipped miners on the bundled example held-out families
(families.py) at each difficulty level, separately from the public
generator. The gap between public-generator score (~0.99) and
held-out score is the teaching-to-the-test headroom the rotation
exists to defend; difficulty 2 (initial-only names, spaced IDs,
informal notes) is where generalisation is actually tested.

Usage:
    PYTHONPATH=src python3 scripts/evaluate_families.py --seeds 50
"""
from __future__ import annotations

import argparse

from redactproof.families import HELDOUT_FAMILIES, generate_family_task
from redactproof.miners import HonestMiner, KeywordOnlyMiner
from redactproof.ner_miner import NerMiner, ner_available
from redactproof.scoring import score_response


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=50)
    args = ap.parse_args()
    miners = [("honest", HonestMiner()), ("keyword-only", KeywordOnlyMiner())]
    if ner_available():
        miners.append(("ner", NerMiner()))
    else:
        print("ner miner: spaCy model unavailable, skipped")
    for difficulty in (0, 1, 2):
        tasks = [generate_family_task(seed, "eval", family, difficulty)
                 for family in sorted(HELDOUT_FAMILIES)
                 for seed in range(args.seeds)]
        for name, miner in miners:
            scores = [score_response(t, miner(t.miner_view())).score
                      for t in tasks]
            print(f"held-out families difficulty {difficulty} "
                  f"({len(tasks)} docs) — {name}: "
                  f"mean {sum(scores)/len(scores):.4f}, "
                  f"min {min(scores):.4f}")
    for family in sorted(HELDOUT_FAMILIES):
        tasks = [generate_family_task(seed, "eval", family, 2)
                 for seed in range(args.seeds)]
        for name, miner in miners:
            if name == "keyword-only":
                continue
            scores = [score_response(t, miner(t.miner_view())).score
                      for t in tasks]
            print(f"  difficulty 2 {family} — {name}: "
                  f"mean {sum(scores)/len(scores):.4f}")


if __name__ == "__main__":
    main()
