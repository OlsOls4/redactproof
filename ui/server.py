#!/usr/bin/env python3
"""RedactProof demo UI server (stdlib only, zero dependencies).

Serves ui/index.html and a live round endpoint that runs the real
generator / miners / scoring code — no precomputed numbers.

    PYTHONPATH=src python3 ui/server.py --port 8095
    open http://127.0.0.1:8095

Endpoints:
    GET  /                      the demo page
    GET  /api/round?seed=7&doc_type=hospital_discharge
    GET  /api/simulator?rounds=20&seed=7
    GET  /api/buyer/sample?seed=11&doc_type=hospital_discharge
    POST /api/buyer             {text, tier, doc_type, seed, source}

All sample documents are synthetic; adversarial miners are labelled
synthetic. The validator round and buyer consensus run the real miner /
scoring code in this local process. Miner UIDs/hotkeys are the live
testnet NetUID 816 identities, shown for the audit receipt; this page
does not query the chain or take payment (metering is mock, labelled).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from redactproof.generator import DOC_TYPES, generate_task  # noqa: E402
from redactproof.miners import (HonestMiner, KeywordOnlyMiner,  # noqa: E402
                                RedactAllMiner, RedactNothingMiner,
                                copied_response)
from redactproof.ner_miner import NerMiner, ner_available  # noqa: E402
from redactproof.scoring import adjudicate_round  # noqa: E402
from redactproof.simulator import run_simulation  # noqa: E402
from redactproof.types import REPLACEMENT, Span, TaskView, apply_redactions  # noqa: E402

UI_DIR = Path(__file__).resolve().parent

MINER_META = {
    "honest-1": ("Honest miner", "Reference heuristic miner", False),
    "keyword-only": ("Keyword-only", "IDs only; leaks names, addresses, DOB", True),
    "redact-all": ("Redact-all", "Lazy: destroys the document", True),
    "redact-nothing": ("Redact-nothing", "Lazy: leaks everything", True),
    "copier": ("Copier", "Resubmits honest answer on its own variant", True),
}


def _segments(task, resp):
    """Annotated view of one miner's answer against its own variant.

    Segment classes: text (preserved), token (correct redaction),
    over (non-PII destroyed), leak (planted PII left visible).
    """
    text = task.text
    gt_chars = set()
    for s in task.ground_truth:
        gt_chars.update(range(s.start, s.end))
    pred = sorted((s for s in resp.spans if 0 <= s.start < s.end <= len(text)),
                  key=lambda s: s.start)
    pred_at = {}
    for s in pred:
        for i in range(s.start, s.end):
            pred_at.setdefault(i, s)
    segs, i = [], 0
    while i < len(text):
        span = pred_at.get(i)
        if span is not None and span.start == i:
            covered = set(range(span.start, span.end))
            cls = "token" if covered & gt_chars and len(covered - gt_chars) <= len(covered & gt_chars) else "over"
            segs.append({"cls": cls, "text": REPLACEMENT.get(span.label, "[REDACTED]"),
                         "label": span.label})
            i = span.end
            continue
        cls = "leak" if i in gt_chars else "text"
        j = i
        while j < len(text) and j not in pred_at and (j in gt_chars) == (cls == "leak"):
            j += 1
        segs.append({"cls": cls, "text": text[i:j]})
        i = j
    return segs


def run_demo_round(seed: int, doc_type: str) -> dict:
    ids = list(MINER_META)
    tasks = {mid: generate_task(seed, variant_id=mid, doc_type=doc_type) for mid in ids}
    honest = HonestMiner("honest-1")(tasks["honest-1"].miner_view())
    responses = [
        honest,
        KeywordOnlyMiner()(tasks["keyword-only"].miner_view()),
        RedactAllMiner()(tasks["redact-all"].miner_view()),
        RedactNothingMiner()(tasks["redact-nothing"].miner_view()),
        copied_response(honest, "copier", tasks["copier"].task_id),
    ]
    breakdowns, weights = adjudicate_round(tasks, responses)
    by_id = {bd.miner_id: bd for bd in breakdowns}
    display = tasks["honest-1"]
    miners = []
    for resp in responses:
        bd = by_id[resp.miner_id]
        name, blurb, adversarial = MINER_META[resp.miner_id]
        miners.append({
            "id": resp.miner_id, "name": name, "blurb": blurb,
            "adversarial": adversarial,
            "score": bd.score, "weight": round(weights[resp.miner_id], 6),
            "weighted_recall": bd.weighted_recall,
            "char_precision": bd.char_precision,
            "utility_loss": bd.utility_loss,
            "format_penalty": bd.format_penalty,
            "leaked": list(bd.leaked), "flags": list(bd.flags),
            "segments": _segments(tasks[resp.miner_id], resp),
        })
    miners.sort(key=lambda m: -m["weight"])
    return {
        "seed": seed, "doc_type": doc_type, "synthetic": True,
        "adversarial_miners_labelled": True, "live_testnet": False,
        "document": {
            "text": display.text,
            "ground_truth": [{"start": s.start, "end": s.end, "label": s.label,
                              "canary": s.canary, "text": s.text_in(display.text)}
                             for s in display.ground_truth],
            "hard_negatives": [{"start": s.start, "end": s.end,
                                "text": s.text_in(display.text)}
                               for s in display.hard_negatives],
        },
        "miners": miners,
    }


# --- Buyer artefact -----------------------------------------------------
# Live testnet identities (NetUID 816). Public hotkeys only; the buyer
# demo executes the same miner code locally and says so on the receipt.
NETUID = 816
BUYER_MINERS = [
    {"id": "honest-1", "name": "Honest miner", "kind": "heuristic",
     "uid": 1, "hotkey": "5CMSFrvzDBn7vVquPB3ZfPkc2C1qvbAssmPbS7hzHdzRunG3"},
    {"id": "ner-1", "name": "NER miner", "kind": "spaCy NER + patterns",
     "uid": 2, "hotkey": "5CrRaYFvGWqRgYhtb8UHJTVA6EpXFqcXXmWbxYh9q2fe3L6a"},
]
TIERS = {
    "structured": {"label": "Structured", "price_per_page_usd": 0.05,
                   "blurb": "Forms, IDs, tabular records"},
    "narrative": {"label": "Narrative", "price_per_page_usd": 0.10,
                  "blurb": "Letters, discharge notes, claims"},
    "assured": {"label": "Assured", "price_per_page_usd": 0.25,
                "blurb": "Dual-miner consensus + audit receipt"},
}
MAX_BUYER_CHARS = 20000
CHARS_PER_PAGE = 3000


def buyer_sample(seed: int, doc_type: str) -> dict:
    task = generate_task(seed, variant_id="buyer-sample", doc_type=doc_type)
    return {"synthetic": True, "seed": seed, "doc_type": doc_type,
            "text": task.text,
            "warning": "Synthetic sample document. Do not paste real PII "
                       "into this demo."}


def _span_dict(text, span, agreed):
    return {"start": span.start, "end": span.end, "label": span.label,
            "text": text[span.start:span.end], "agreed": agreed}


def _consensus(text, span_sets):
    """Union of both miners' spans; a span is a disagreement when only
    one miner proposed anything overlapping it (or labels differ)."""
    flat = [(mi, s) for mi, spans in enumerate(span_sets) for s in spans
            if 0 <= s.start < s.end <= len(text)]
    disagreements = []
    for mi, s in flat:
        others = [o for mj, o in flat if mj != mi and s.overlaps(o)]
        if not others:
            disagreements.append({**_span_dict(text, s, False),
                                  "miner": BUYER_MINERS[mi]["id"],
                                  "reason": "only this miner flagged it"})
        elif all(o.label != s.label for o in others):
            disagreements.append({**_span_dict(text, s, False),
                                  "miner": BUYER_MINERS[mi]["id"],
                                  "reason": "miners disagree on label"})
    # Merge overlapping union spans (keep the more severe/first label).
    merged: list[Span] = []
    for _, s in sorted(flat, key=lambda x: (x[1].start, -(x[1].end))):
        if merged and s.start < merged[-1].end:
            prev = merged[-1]
            if s.end > prev.end:
                merged[-1] = Span(prev.start, s.end, prev.label)
        else:
            merged.append(s)
    disagree_ranges = [(d["start"], d["end"]) for d in disagreements]
    segments, pos = [], 0
    for s in merged:
        if s.start > pos:
            segments.append({"cls": "text", "text": text[pos:s.start]})
        disputed = any(s.start < e and st < s.end
                       for st, e in disagree_ranges)
        segments.append({"cls": "disputed" if disputed else "token",
                         "text": REPLACEMENT.get(s.label, "[REDACTED]"),
                         "label": s.label})
        pos = s.end
    if pos < len(text):
        segments.append({"cls": "text", "text": text[pos:]})
    agreed = len(merged) - sum(
        1 for s in merged
        if any(s.start < e and st < s.end for st, e in disagree_ranges))
    return merged, disagreements, segments, agreed


def run_buyer(text: str, tier: str = "assured",
              doc_type: str = "hospital_discharge", seed: int = 11,
              source: str = "synthetic-sample") -> dict:
    text = (text or "").strip("\n")
    if not text.strip():
        raise ValueError("document text is empty")
    if len(text) > MAX_BUYER_CHARS:
        raise ValueError(f"document too long for demo (max {MAX_BUYER_CHARS} chars)")
    if tier not in TIERS:
        raise ValueError(f"tier must be one of {sorted(TIERS)}")
    if doc_type not in DOC_TYPES:
        raise ValueError(f"doc_type must be one of {DOC_TYPES}")
    started = time.perf_counter()
    view = TaskView(task_id="buyer-doc", doc_type=doc_type, text=text)
    miners = [HonestMiner("honest-1"), NerMiner("ner-1")]
    responses = [m(view) for m in miners]
    merged, disagreements, segments, agreed = _consensus(
        text, [r.spans for r in responses])
    redacted = apply_redactions(text, merged)
    preserved = 1.0 - (sum(s.end - s.start for s in merged) / len(text))

    # Planted-canary audit: same miners, fresh synthetic variants with
    # known ground truth. This is the measured leak rate on the receipt;
    # it does not claim the buyer document itself had ground truth.
    audit_tasks = {m["id"]: generate_task(seed, variant_id=m["id"],
                                          doc_type=doc_type)
                   for m in BUYER_MINERS}
    audit_responses = [miners[i](audit_tasks[m["id"]].miner_view())
                       for i, m in enumerate(BUYER_MINERS)]
    breakdowns, weights = adjudicate_round(audit_tasks, audit_responses)
    by_id = {bd.miner_id: bd for bd in breakdowns}
    miner_rows = []
    for meta, resp in zip(BUYER_MINERS, audit_responses):
        bd = by_id[meta["id"]]
        miner_rows.append({
            **meta,
            "spans_on_buyer_doc": len(
                responses[BUYER_MINERS.index(meta)].spans),
            "audit_score": round(bd.score, 6),
            "audit_weighted_recall": round(bd.weighted_recall, 6),
            "audit_leak_rate": round(1.0 - bd.weighted_recall, 6),
            "audit_utility_preserved": round(1.0 - bd.utility_loss, 6),
            "weight": round(weights[meta["id"]], 6),
            "flags": list(bd.flags),
        })
    pages = max(1, math.ceil(len(text) / CHARS_PER_PAGE))
    price = TIERS[tier]["price_per_page_usd"]
    receipt = {
        "receipt_version": 1,
        "product": "RedactProof audit receipt",
        "issued_at_utc": datetime.now(timezone.utc).isoformat(
            timespec="seconds"),
        "netuid": NETUID,
        "network": "Bittensor testnet (identities); local demo execution",
        "execution": "miner code run in the local demo process; "
                     "no chain query, no payment taken",
        "document": {
            "source": source,
            "synthetic_sample": source == "synthetic-sample",
            "doc_type": doc_type,
            "chars": len(text),
            "sha256": hashlib.sha256(text.encode()).hexdigest(),
            "stored": False,
        },
        "tier": {"id": tier, **TIERS[tier]},
        "metering": {"mock": True, "pages": pages,
                     "chars_per_page": CHARS_PER_PAGE,
                     "amount_usd": round(pages * price, 2),
                     "note": "Mock metering for demo — no charge."},
        "consensus": {
            "method": "union of dual-miner spans; disagreements flagged, "
                      "never silently dropped",
            "spans_redacted": len(merged),
            "agreed_spans": agreed,
            "disagreements": disagreements,
            "utility_preserved_buyer_doc": round(preserved, 6),
        },
        "canary_audit": {
            "synthetic": True, "seed": seed, "doc_type": doc_type,
            "note": "Measured on planted-canary synthetic variants with "
                    "known ground truth; the buyer document itself has "
                    "no ground truth in this demo.",
            "miners": miner_rows,
        },
        "ner_model_available": ner_available(),
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
        "labels": ["synthetic audit documents", "mock metering",
                   "local demo execution", "no real PII requested"],
    }
    return {
        "synthetic_sample": source == "synthetic-sample",
        "mock_metering": True, "netuid": NETUID, "tier": tier,
        "redacted_text": redacted, "segments": segments,
        "disagreements": disagreements,
        "spans_redacted": len(merged), "agreed_spans": agreed,
        "utility_preserved": round(preserved, 6),
        "miners": miner_rows, "receipt": receipt,
    }


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        url = urlparse(self.path)
        q = parse_qs(url.query)
        try:
            if url.path in ("/", "/index.html"):
                self._send(200, (UI_DIR / "index.html").read_bytes(),
                           "text/html; charset=utf-8")
            elif url.path == "/api/round":
                seed = int(q.get("seed", ["7"])[0])
                doc_type = q.get("doc_type", ["hospital_discharge"])[0]
                if doc_type not in DOC_TYPES:
                    raise ValueError(f"doc_type must be one of {DOC_TYPES}")
                self._send(200, json.dumps(run_demo_round(seed, doc_type)),
                           "application/json")
            elif url.path == "/api/simulator":
                rounds = max(1, min(200, int(q.get("rounds", ["20"])[0])))
                seed = int(q.get("seed", ["7"])[0])
                self._send(200, json.dumps(run_simulation(rounds, seed)),
                           "application/json")
            elif url.path == "/api/buyer/sample":
                seed = int(q.get("seed", ["11"])[0])
                doc_type = q.get("doc_type", ["hospital_discharge"])[0]
                if doc_type not in DOC_TYPES:
                    raise ValueError(f"doc_type must be one of {DOC_TYPES}")
                self._send(200, json.dumps(buyer_sample(seed, doc_type)),
                           "application/json")
            elif url.path == "/health":
                self._send(200, json.dumps({"ok": True}), "application/json")
            else:
                self._send(404, json.dumps({"error": "not found"}), "application/json")
        except Exception as exc:  # surface, never fake a result
            self._send(500, json.dumps({"error": str(exc)}), "application/json")

    def do_POST(self):  # noqa: N802
        url = urlparse(self.path)
        try:
            if url.path != "/api/buyer":
                self._send(404, json.dumps({"error": "not found"}),
                           "application/json")
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 200_000:
                raise ValueError("invalid request body size")
            payload = json.loads(self.rfile.read(length))
            result = run_buyer(
                str(payload.get("text", "")),
                tier=str(payload.get("tier", "assured")),
                doc_type=str(payload.get("doc_type", "hospital_discharge")),
                seed=int(payload.get("seed", 11)),
                source=str(payload.get("source", "pasted")))
            self._send(200, json.dumps(result), "application/json")
        except Exception as exc:  # surface, never fake a result
            self._send(400, json.dumps({"error": str(exc)}),
                       "application/json")

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


def main():
    ap = argparse.ArgumentParser(description="RedactProof demo UI (offline round)")
    ap.add_argument("--port", type=int, default=8095)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"RedactProof demo at http://{args.host}:{args.port} "
          "(synthetic documents, offline validator round)", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
