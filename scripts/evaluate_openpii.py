"""Held-out external evaluation on ai4privacy OpenPII.

Dataset: ai4privacy/open-pii-masking-500k-ai4privacy, card licence
CC-BY-4.0 (license_name in the dataset card; verify before reuse:
https://huggingface.co/datasets/ai4privacy/open-pii-masking-500k-ai4privacy).
The corpus is NOT redistributed in this repo. Fetch a sample without
an account via the datasets-server rows API, e.g. validation split
rows, keep ``language == "en"``, save as a JSON list of row objects
(or JSONL of the same), and point this script at it.

Mapping (stated, not hidden): privacy_mask spans are ground truth;
there are no hard negatives in OpenPII, so over-redaction is only
penalised via character precision. Labels map GIVENNAME/SURNAME/TITLE
-> NAME, CITY/STREET/BUILDINGNUM/ZIPCODE/STATE/COUNTRY -> ADDRESS,
TELEPHONENUM -> PHONE, EMAIL -> EMAIL, DATE/TIME/AGE -> DOB
(OpenPII DATE is any date, not just birth dates — severity is
therefore overstated vs TAB's quasi handling; read alongside TAB),
IDCARDNUM/PASSPORTNUM/DRIVERLICENSENUM/SOCIALNUM/TAXNUM -> ID_NUMBER,
CREDITCARDNUMBER/ACCOUNTNUM/IBAN -> ACCOUNT, SEX/GENDER/JOB* ->
QUASI_IDENTIFIER. OpenPII text is short synthetic sentences, a
different task from UK regulated documents; the score is a
generalisation probe, reported separately, never blended.

Usage:
    PYTHONPATH=src python3 scripts/evaluate_openpii.py /path/to/en_rows.json
"""
from __future__ import annotations

import argparse
import json
from collections import Counter

from redactproof.miners import HonestMiner, KeywordOnlyMiner
from redactproof.ner_miner import NerMiner, ner_available
from redactproof.scoring import score_response
from redactproof.types import DocumentTask, Span

LABEL_MAP = {
    "GIVENNAME": "NAME", "SURNAME": "NAME", "TITLE": "NAME",
    "CITY": "ADDRESS", "STREET": "ADDRESS", "BUILDINGNUM": "ADDRESS",
    "ZIPCODE": "ADDRESS", "STATE": "ADDRESS", "COUNTRY": "ADDRESS",
    "TELEPHONENUM": "PHONE", "EMAIL": "EMAIL",
    "DATE": "DOB", "TIME": "DOB", "AGE": "QUASI_IDENTIFIER",
    "IDCARDNUM": "ID_NUMBER", "PASSPORTNUM": "ID_NUMBER",
    "DRIVERLICENSENUM": "ID_NUMBER", "SOCIALNUM": "ID_NUMBER",
    "TAXNUM": "ID_NUMBER",
    "CREDITCARDNUMBER": "ACCOUNT", "ACCOUNTNUM": "ACCOUNT",
    "IBAN": "ACCOUNT",
    "SEX": "QUASI_IDENTIFIER", "GENDER": "QUASI_IDENTIFIER",
}


def openpii_tasks(path: str) -> list[DocumentTask]:
    with open(path) as fh:
        raw = fh.read().strip()
    rows = json.loads(raw) if raw.startswith("[") else [
        json.loads(line) for line in raw.splitlines() if line.strip()]
    tasks = []
    for i, row in enumerate(rows):
        gt = tuple(
            Span(int(m["start"]), int(m["end"]),
                 LABEL_MAP.get(m["label"], "QUASI_IDENTIFIER"))
            for m in row.get("privacy_mask", []))
        tasks.append(DocumentTask(
            task_id=f"openpii-{row.get('uid', i)}", doc_type="openpii",
            text=row["source_text"], ground_truth=gt,
            variant_id="openpii", synthetic=True))
    return tasks


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", help="JSON list / JSONL of OpenPII rows (en)")
    args = ap.parse_args()
    tasks = openpii_tasks(args.path)
    miners = [("honest", HonestMiner()), ("keyword-only", KeywordOnlyMiner())]
    if ner_available():
        miners.append(("ner", NerMiner()))
    else:
        print("ner miner: spaCy model unavailable, skipped")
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
                    cov = sum(max(0, min(gt.end, s.end)
                                  - max(gt.start, s.start))
                              for s in resp.spans) / (gt.end - gt.start)
                    if cov >= 0.5:
                        covered[gt.label] += 1
        print(f"OpenPII en {len(tasks)} docs — {name}: "
              f"mean score {sum(scores)/len(scores):.4f}, "
              f"mean weighted recall {sum(recalls)/len(recalls):.4f}, "
              f"min score {min(scores):.4f}")
        if name in ("honest", "ner"):
            for label in sorted(total):
                print(f"  {label:<18} covered {covered[label]}/{total[label]} "
                      f"({covered[label]/total[label]:.1%})")


if __name__ == "__main__":
    main()
