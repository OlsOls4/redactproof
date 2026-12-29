"""Held-out external evaluation on the Text Anonymization Benchmark (TAB).

TAB: 1,268 ECHR court cases, MIT licence
(https://github.com/NorskRegnesentral/text-anonymization-benchmark).
Download echr_dev.json from that repo (no account/card) and point this
script at it; the corpus itself is NOT redistributed in this repo.

Mapping (stated, not hidden): mentions with identifier_type DIRECT or
QUASI are ground truth; NO_MASK mentions are hard negatives. Entity
types map PERSON->NAME, CODE->ID_NUMBER, LOC->ADDRESS, DATETIME->DOB,
ORG/DEM/MISC/QUANTITY->QUASI_IDENTIFIER. TAB quasi-identifiers include
ordinary dates, organisations and demographics a UK-PII heuristic miner
is not built to catch, so this score is expected to sit well below the
generator and hand-written scores. That gap is the point of measuring it.

Usage:
    PYTHONPATH=src python3 scripts/evaluate_tab.py /path/to/echr_dev.json --docs 50
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict

from redactproof.miners import HonestMiner, KeywordOnlyMiner
from redactproof.ner_miner import NerMiner, ner_available
from redactproof.scoring import score_response
from redactproof.types import DocumentTask, Span

LABEL_MAP = {
    "PERSON": "NAME",
    "CODE": "ID_NUMBER",
    "LOC": "ADDRESS",
    "DATETIME": "DOB",
    "ORG": "QUASI_IDENTIFIER",
    "DEM": "QUASI_IDENTIFIER",
    "MISC": "QUASI_IDENTIFIER",
    "QUANTITY": "QUASI_IDENTIFIER",
}


def tab_tasks(path: str, docs: int, direct_only: bool = False) -> list[DocumentTask]:
    with open(path) as fh:
        corpus = json.load(fh)
    tasks = []
    for doc in corpus[:docs]:
        annotator = sorted(doc["annotations"])[0]
        gt, hard = [], []
        for m in doc["annotations"][annotator]["entity_mentions"]:
            span = Span(m["start_offset"], m["end_offset"],
                        LABEL_MAP.get(m["entity_type"], "QUASI_IDENTIFIER"))
            if m["identifier_type"] == "DIRECT" or (
                    m["identifier_type"] == "QUASI" and not direct_only):
                gt.append(span)
            else:
                hard.append(span)
        tasks.append(DocumentTask(
            task_id=f"tab-{doc['doc_id']}", doc_type="tab_echr",
            text=doc["text"], ground_truth=tuple(gt),
            hard_negatives=tuple(hard), variant_id="tab", synthetic=False))
    return tasks


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", help="path to echr_dev.json (TAB, MIT)")
    ap.add_argument("--docs", type=int, default=50)
    ap.add_argument("--direct-only", action="store_true",
                    help="ground truth = DIRECT identifiers only")
    args = ap.parse_args()
    tasks = tab_tasks(args.path, args.docs, args.direct_only)
    miners = [("honest", HonestMiner()), ("keyword-only", KeywordOnlyMiner())]
    if ner_available():
        miners.append(("ner", NerMiner()))
    else:
        print("ner miner: spaCy model unavailable, skipped (fallback = honest + code patterns)")
    for name, miner in miners:
        scores, recalls = [], []
        covered: Counter = Counter()
        total: Counter = Counter()
        for task in tasks:
            resp = miner(task.miner_view())
            bd = score_response(task, resp)
            scores.append(bd.score)
            recalls.append(bd.weighted_recall)
            if name in ("honest", "ner"):
                for gt in task.ground_truth:
                    total[gt.label] += 1
                    cov = sum(max(0, min(gt.end, s.end) - max(gt.start, s.start))
                              for s in resp.spans) / (gt.end - gt.start)
                    if cov >= 0.5:
                        covered[gt.label] += 1
        print(f"TAB dev first {len(tasks)} docs "
              f"({'DIRECT only' if args.direct_only else 'DIRECT+QUASI'}) — {name}: "
              f"mean score {sum(scores)/len(scores):.4f}, "
              f"mean weighted recall {sum(recalls)/len(recalls):.4f}, "
              f"min score {min(scores):.4f}")
        if name in ("honest", "ner"):
            for label in sorted(total):
                print(f"  {label:<18} covered {covered[label]}/{total[label]} "
                      f"({covered[label]/total[label]:.1%})")


if __name__ == "__main__":
    main()
