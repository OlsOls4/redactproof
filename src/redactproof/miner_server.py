"""Miner HTTP service (stdlib only; bittensor optional for auth).

Commit-reveal protocol (what the live validator scores):

POST /commit  {"task_id": ..., "doc_type": ..., "text": ..., "tier": ...}
           -> {"miner_id", "task_id", "commitment", "hotkey",
               "signature"}   (hash only; response+salt stay local)
POST /reveal  {"task_id": ...}
           -> {"response": MinerResponse JSON, "salt": ...}
              (only meaningful after the validator's commit window
              closes; the validator rejects early/late reveals and any
              reveal not hashing to the on-time commitment)

POST /redact  legacy direct response, kept for diagnostics/back-compat;
              the live validator no longer scores it.
GET  /health  -> {"ok": true, "miner": ..., "kind": ..., "netuid": 816,
                  "protocol": "commit-reveal/1"}

With a signing wallet configured (``--wallet-name/--wallet-path/
--wallet-hotkey``) the commitment is signed with the miner hotkey via
``bittensor.http_auth.sign`` over ``protocol.commitment_message`` so
the validator can verify the hash came from the registered hotkey.
Without one, ``signature`` is null and the validator's
``require_signed_commitments`` config decides whether that scores.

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
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

from .miners import (AssuredSpecialistMiner, HonestMiner, KeywordOnlyMiner,
                     RedactAllMiner, RedactNothingMiner)
from .protocol import commitment, commitment_message
from .types import MinerResponse, TaskView

NETUID = 816
KINDS = ("honest", "ner", "assured-specialist", "keyword",
         "redact-all", "redact-nothing")
# Pending commitments expire so a miner cannot be memory-flooded with
# unrevealed tasks; the validator's reveal window is far shorter.
PENDING_TTL_S = 600.0

# signer(message_bytes) -> JSON-serialisable signed envelope
CommitmentSigner = Callable[[bytes], object]


def build_miner(kind: str, miner_id: str):
    if kind == "honest":
        return HonestMiner(miner_id)
    if kind == "ner":
        from .ner_miner import NerMiner  # optional spaCy; graceful fallback
        return NerMiner(miner_id)
    if kind == "assured-specialist":
        return AssuredSpecialistMiner(miner_id)
    if kind == "keyword":
        return KeywordOnlyMiner(miner_id)
    if kind == "redact-all":
        return RedactAllMiner(miner_id)
    if kind == "redact-nothing":
        return RedactNothingMiner(miner_id)
    raise ValueError(f"unknown miner kind {kind!r}; choose from {KINDS}")


def wallet_signer(wallet, receiver_ss58: str = "") -> CommitmentSigner:
    """Sign commitment messages with the miner hotkey (btauth/1)."""
    import bittensor as bt

    def sign(message: bytes):
        return bt.http_auth.sign(
            wallet, method="POST", path="/commit-response", body=message,
            receiver_ss58=receiver_ss58 or None)
    return sign


def make_handler(miner_id: str, kind: str = "honest",
                 hotkey_ss58: str = "", require_auth: bool = False,
                 trusted_senders: tuple[str, ...] = (),
                 signer: CommitmentSigner | None = None):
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
    # task_id -> (response, salt, stored_at); one pending answer per task
    pending: dict[str, tuple[MinerResponse, str, float]] = {}
    lock = threading.Lock()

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
                                 "protocol": "commit-reveal/1",
                                 "signs_commitments": signer is not None,
                                 "synthetic_only": True})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path not in ("/commit", "/reveal", "/redact"):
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
                                    path=self.path,
                                    self_hotkey_ss58=hotkey_ss58)
                except Exception as exc:  # AuthError subclass; safe message
                    self._send(401, {"error": f"unauthenticated: {exc}"})
                    return
            try:
                payload = json.loads(raw)
            except Exception as exc:  # malformed body
                self._send(400, {"error": f"bad json: {exc}"})
                return
            if self.path == "/reveal":
                task_id = str(payload.get("task_id", ""))
                with lock:
                    entry = pending.pop(task_id, None)
                if entry is None:
                    self._send(404, {"error": "no pending commitment "
                                              "for task_id"})
                    return
                resp, salt, _ = entry
                self._send(200, {"response": resp.to_dict(), "salt": salt})
                return
            try:
                task = TaskView.from_dict(payload)
            except Exception as exc:  # malformed task
                self._send(400, {"error": f"bad task: {exc}"})
                return
            resp = miner(task)
            if self.path == "/redact":  # legacy direct, unscored live
                self._send(200, resp.to_dict())
                return
            # /commit: keep response+salt local, return signed hash only.
            salt = secrets.token_hex(16)
            digest = commitment(resp, salt)
            now = time.monotonic()
            with lock:
                for stale in [k for k, v in pending.items()
                              if now - v[2] > PENDING_TTL_S]:
                    del pending[stale]
                pending[task.task_id] = (resp, salt, now)
            signature = None
            if signer is not None:
                signature = signer(commitment_message(
                    miner_id, task.task_id, digest))
            self._send(200, {"miner_id": miner_id, "task_id": task.task_id,
                             "commitment": digest, "hotkey": hotkey_ss58,
                             "signature": signature})

        def log_message(self, *args) -> None:  # keep stdout clean
            pass

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description="RedactProof miner service")
    ap.add_argument("--miner-id", default="honest-1")
    ap.add_argument("--kind", default="honest", choices=KINDS,
                    help="honest=regex, ner=spaCy+regex, "
                         "assured-specialist=terse-tier specialist, "
                         "redact-all is a labelled simulated adversary")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8091)
    ap.add_argument("--hotkey-ss58", default="")
    ap.add_argument("--require-auth", action="store_true",
                    help="require btauth/1 hotkey-signed requests")
    ap.add_argument("--trusted-sender", action="append", default=[],
                    help="validator hotkey SS58 allowed to query "
                         "(repeatable; required with --require-auth)")
    ap.add_argument("--wallet-name", default="",
                    help="sign commitments with this wallet's hotkey")
    ap.add_argument("--wallet-path", default="")
    ap.add_argument("--wallet-hotkey", default="default")
    args = ap.parse_args()
    signer = None
    if args.wallet_name:
        import bittensor as bt  # optional; fail closed if unavailable
        wallet = bt.Wallet(name=args.wallet_name,
                           hotkey=args.wallet_hotkey, path=args.wallet_path)
        signer = wallet_signer(
            wallet, receiver_ss58=args.trusted_sender[0]
            if args.trusted_sender else "")
    server = ThreadingHTTPServer(
        (args.host, args.port),
        make_handler(args.miner_id, args.kind, args.hotkey_ss58,
                     args.require_auth, tuple(args.trusted_sender),
                     signer=signer))
    print(f"miner {args.miner_id} ({args.kind}) listening on "
          f"{args.host}:{args.port} netuid={NETUID} "
          f"auth={args.require_auth} signs={signer is not None}",
          flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
