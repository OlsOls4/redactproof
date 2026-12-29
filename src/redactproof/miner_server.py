"""Miner HTTP service (stdlib only).

POST /redact  {"task_id": ..., "doc_type": ..., "text": ...}
           -> MinerResponse JSON (redacted_text + typed spans)
GET  /health  -> {"ok": true, "miner": ...}

Testnet wave: publish this endpoint via bittensor 11 ``ServeAxon`` and
require hotkey-signed headers (``bittensor.http_auth``) from validators.
"""
from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

from .miners import HonestMiner
from .types import TaskView


def make_handler(miner_id: str):
    miner = HonestMiner(miner_id)

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, payload: dict) -> None:
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                self._send(200, {"ok": True, "miner": miner_id})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/redact":
                self._send(404, {"error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length", 0))
                task = TaskView.from_dict(json.loads(self.rfile.read(length)))
            except Exception as exc:  # malformed task
                self._send(400, {"error": f"bad task: {exc}"})
                return
            self._send(200, miner(task).to_dict())

        def log_message(self, *args) -> None:  # keep stdout clean
            pass

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description="RedactProof miner service")
    ap.add_argument("--miner-id", default="honest-1")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8091)
    args = ap.parse_args()
    server = HTTPServer((args.host, args.port), make_handler(args.miner_id))
    print(f"miner {args.miner_id} listening on {args.host}:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
