"""Miner HTTP service (stdlib only; bittensor optional for auth).

POST /redact  {"task_id": ..., "doc_type": ..., "text": ...}
           -> MinerResponse JSON (redacted_text + typed spans)
GET  /health  -> {"ok": true, "miner": ..., "kind": ..., "netuid": 816}

Live testnet (NetUID 816): the endpoint is published via bittensor 11
``ServeAxon`` (tunnel ingress ip:443) and, with ``--require-auth``,
validators must present hotkey-signed headers (``bittensor.http_auth``,
protocol ``btauth/1``) addressed to this miner's hotkey. Auth needs the
optional ``bittensor`` package; without it the flag fails closed at
startup rather than silently serving unauthenticated.
"""
from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .miners import (HonestMiner, KeywordOnlyMiner, RedactAllMiner,
                     RedactNothingMiner)
from .types import TaskView

NETUID = 816
KINDS = ("honest", "ner", "keyword", "redact-all", "redact-nothing")


def build_miner(kind: str, miner_id: str):
    if kind == "honest":
        return HonestMiner(miner_id)
    if kind == "ner":
        from .ner_miner import NerMiner  # optional spaCy; graceful fallback
        return NerMiner(miner_id)
    if kind == "keyword":
        return KeywordOnlyMiner(miner_id)
    if kind == "redact-all":
        return RedactAllMiner(miner_id)
    if kind == "redact-nothing":
        return RedactNothingMiner(miner_id)
    raise ValueError(f"unknown miner kind {kind!r}; choose from {KINDS}")


def make_handler(miner_id: str, kind: str = "honest",
                 hotkey_ss58: str = "", require_auth: bool = False,
                 trusted_senders: tuple[str, ...] = ()):
    miner = build_miner(kind, miner_id)
    verifier = None
    if require_auth:
        if not hotkey_ss58:
            raise ValueError("--require-auth needs --hotkey-ss58")
        import bittensor as bt  # optional dependency, fail closed
        if not trusted_senders:
            raise ValueError("--require-auth needs --trusted-sender "
                             "(validator hotkey SS58, repeatable)")
        # crypto-type code 1 = sr25519 (bittensor.http_auth)
        bt.http_auth.configure_verifier(
            hotkey_ss58,
            trusted_sender_schemes={s: 1 for s in trusted_senders})
        verifier = bt.http_auth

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
                self._send(200, {"ok": True, "miner": miner_id, "kind": kind,
                                 "netuid": NETUID, "hotkey": hotkey_ss58,
                                 "auth": bool(require_auth),
                                 "synthetic_only": True})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/redact":
                self._send(404, {"error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(length)
            except Exception as exc:
                self._send(400, {"error": f"bad body: {exc}"})
                return
            if verifier is not None:
                try:
                    verifier.verify(dict(self.headers), raw, method="POST",
                                    path="/redact",
                                    self_hotkey_ss58=hotkey_ss58)
                except Exception as exc:  # AuthError subclass; safe message
                    self._send(401, {"error": f"unauthenticated: {exc}"})
                    return
            try:
                task = TaskView.from_dict(json.loads(raw))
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
    ap.add_argument("--kind", default="honest", choices=KINDS,
                    help="honest=regex, ner=spaCy+regex, redact-all is a "
                         "labelled simulated adversary")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8091)
    ap.add_argument("--hotkey-ss58", default="")
    ap.add_argument("--require-auth", action="store_true",
                    help="require btauth/1 hotkey-signed requests")
    ap.add_argument("--trusted-sender", action="append", default=[],
                    help="validator hotkey SS58 allowed to query "
                         "(repeatable; required with --require-auth)")
    args = ap.parse_args()
    server = ThreadingHTTPServer(
        (args.host, args.port),
        make_handler(args.miner_id, args.kind, args.hotkey_ss58,
                     args.require_auth, tuple(args.trusted_sender)))
    print(f"miner {args.miner_id} ({args.kind}) listening on "
          f"{args.host}:{args.port} netuid={NETUID} "
          f"auth={args.require_auth}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
