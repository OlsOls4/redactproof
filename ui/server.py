#!/usr/bin/env python3
"""RedactProof demo UI server (stdlib only, zero dependencies).

Serves ui/index.html and a live round endpoint that runs the real
generator / miners / scoring code — no precomputed numbers.

    PYTHONPATH=src python3 ui/server.py --port 8095
    open http://127.0.0.1:8095

Endpoints:
    GET /                      the demo page
    GET /api/round?seed=7&doc_type=hospital_discharge
    GET /api/simulator?rounds=20&seed=7

All documents are synthetic; adversarial miners are labelled synthetic.
This is the offline validator round, not a live testnet subnet.
"""
from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from redactproof.generator import DOC_TYPES, generate_task  # noqa: E402
from redactproof.miners import (HonestMiner, KeywordOnlyMiner,  # noqa: E402
                                RedactAllMiner, RedactNothingMiner,
                                copied_response)
from redactproof.scoring import adjudicate_round  # noqa: E402
from redactproof.simulator import run_simulation  # noqa: E402
from redactproof.types import REPLACEMENT  # noqa: E402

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
            elif url.path == "/health":
                self._send(200, json.dumps({"ok": True}), "application/json")
            else:
                self._send(404, json.dumps({"error": "not found"}), "application/json")
        except Exception as exc:  # surface, never fake a result
            self._send(500, json.dumps({"error": str(exc)}), "application/json")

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
