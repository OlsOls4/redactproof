"""Live testnet validator for RedactProof NetUID 816.

One round: sync metagraph (optional bittensor) -> generate a per-miner
variant -> query each miner endpoint over HTTP with a hotkey-signed
``btauth/1`` request (when a wallet is configured) -> score/adjudicate
with the same code as the offline validator -> SetWeights on testnet,
respecting the chain weights rate limit and commit-reveal.

Config is a JSON file (see ``neurons/validator.py --help``); wallet paths
and passwords come from the environment / config file kept outside the
repo, never from committed code. Without bittensor installed the round
still runs against HTTP endpoints and reports ``weights_tx: null``.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import time
import urllib.request
from pathlib import Path

from .generator import generate_task
from .miners import KeywordOnlyMiner
from .protocol import commitment, verify_commitment
from .scoring import adjudicate_round, score_response
from .types import MinerResponse

NETUID = 816


def query_miner(url: str, task_view: dict, wallet=None,
                receiver_ss58: str = "", timeout: float = 20.0):
    """POST /redact; returns (MinerResponse, latency_ms)."""
    body = json.dumps(task_view).encode()
    headers = {"Content-Type": "application/json"}
    if wallet is not None:
        import bittensor as bt
        headers.update(bt.http_auth.sign(
            wallet, method="POST", path="/redact", body=body,
            receiver_ss58=receiver_ss58 or None))
    req = urllib.request.Request(url.rstrip("/") + "/redact", data=body,
                                 headers=headers, method="POST")
    # Respect egress proxy env (some VMs can only reach https via proxy);
    # localhost fallback bypasses it via no_proxy handling in ProxyHandler.
    proxies = {k: os.environ[v] for k, v in
               (("https", "https_proxy"), ("http", "http_proxy"))
               if os.environ.get(v) and "127.0.0.1" not in url
               and "localhost" not in url}
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler(proxies))
    start = time.perf_counter()
    with opener.open(req, timeout=timeout) as resp:
        payload = json.loads(resp.read())
    latency = (time.perf_counter() - start) * 1000.0
    return MinerResponse.from_dict(payload), latency


def run_live_round(seed: int, miners: list[dict], wallet=None) -> dict:
    """miners: [{uid, miner_id, url, hotkey, fallback_url?}]"""
    tasks, responses, latencies, errors = {}, [], {}, {}
    for m in miners:
        mid = m["miner_id"]
        task = generate_task(seed, variant_id=mid)
        tasks[mid] = task
        resp = None
        for url in [m["url"]] + ([m["fallback_url"]]
                                 if m.get("fallback_url") else []):
            try:
                resp, lat = query_miner(url, task.miner_view().to_dict(),
                                        wallet=wallet,
                                        receiver_ss58=m.get("hotkey", ""))
                latencies[mid] = lat
                m["_queried_via"] = url
                break
            except Exception as exc:  # endpoint down: score as empty
                errors[mid] = f"{url}: {exc!r}"[:300]
        if resp is None:
            resp = MinerResponse(mid, task.task_id, "", ())
            latencies[mid] = 30_000.0
        # Commit-reveal bookkeeping (hash binding verified locally; the
        # network commit window is the signed request itself on testnet).
        salt = secrets.token_hex(8)
        if not verify_commitment(resp, salt, commitment(resp, salt)):
            resp = MinerResponse(mid, task.task_id, "", ())
        responses.append(resp)
    baseline = {
        mid: score_response(task, KeywordOnlyMiner("baseline")(
            task.miner_view())).score
        for mid, task in tasks.items()}
    breakdowns, weights = adjudicate_round(
        tasks, responses, baseline_scores=baseline, latencies_ms=latencies)
    uid_weights = {m["uid"]: round(weights.get(m["miner_id"], 0.0), 6)
                   for m in miners}
    return {
        "round_seed": seed, "netuid": NETUID, "synthetic": True,
        "doc_type": next(iter(tasks.values())).doc_type,
        "scores": {bd.miner_id: round(bd.score, 6) for bd in breakdowns},
        "weights_by_miner": {k: round(v, 6) for k, v in weights.items()},
        "weights_by_uid": uid_weights,
        "latencies_ms": {k: round(v, 1) for k, v in latencies.items()},
        "queried_via": {m["miner_id"]: m.get("_queried_via") for m in miners},
        "errors": errors,
        "breakdowns": [bd.to_dict() for bd in breakdowns],
    }


def chain_client(endpoint: str):
    import bittensor as bt
    return bt.SyncClient(endpoint)


def maybe_set_weights(cfg: dict, uid_weights: dict) -> dict:
    """SetWeights if rate limit allows; returns receipt dict (no secrets)."""
    import bittensor as bt
    client = chain_client(cfg.get("chain_endpoint", "ws://127.0.0.1:9945"))
    meta = client.read("metagraph", netuid=NETUID)
    block = client.block
    validator_uid = cfg.get("validator_uid", 0)
    last = meta["last_update"][validator_uid]
    limit = meta.get("weights_rate_limit", 100)
    receipt = {"block": block, "validator_uid": validator_uid,
               "last_update": last, "weights_rate_limit": limit,
               "commit_reveal": meta.get("commit_reveal_weights_enabled"),
               "axons": meta.get("axons"), "hotkeys": meta.get("hotkeys")}
    if block - last < limit:
        receipt["weights_tx"] = None
        receipt["skipped"] = (f"rate limit: {block-last}/{limit} blocks "
                              f"since last update")
        return receipt
    uids = sorted(uid_weights)
    weights = [uid_weights[u] for u in uids]
    if sum(weights) <= 0:
        receipt["weights_tx"] = None
        receipt["skipped"] = "all weights zero"
        return receipt
    weights = [w / sum(weights) for w in weights]
    wallet = bt.Wallet(name=cfg["wallet_name"],
                       hotkey=cfg.get("validator_hotkey", "validator"),
                       path=cfg["wallet_path"])
    result = client.execute(
        bt.SetWeights(netuid=NETUID, uids=uids, weights=weights), wallet)
    receipt["weights_tx"] = {
        "success": str(getattr(result, "success", "")),
        "message": str(getattr(result, "message", ""))[:300],
        "extrinsic_id": str(getattr(result, "extrinsic_id", "")),
        "block_hash": str(getattr(result, "block_hash", "")),
        "fee": str(getattr(result, "fee", "")),
        "uids": uids, "weights": weights,
        "data": str(getattr(result, "data", ""))[:500],
    }
    receipt["weights_on_chain"] = str(
        client.read("weights", netuid=NETUID, mechid=0))[:500]
    receipt["timelocked_commits"] = str(
        client.read("timelocked_weight_commits", netuid=NETUID,
                    mechid=0))[:800]
    return receipt


def main() -> None:
    ap = argparse.ArgumentParser(description="RedactProof live validator")
    ap.add_argument("--config", required=True,
                    help="JSON: {miners:[{uid,miner_id,url,hotkey,"
                         "fallback_url}], wallet_name, wallet_path, "
                         "validator_hotkey, validator_uid, "
                         "chain_endpoint}")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--loop-seconds", type=int, default=0,
                    help="0 = one round; else repeat every N seconds")
    ap.add_argument("--log", default="",
                    help="append JSONL round receipts to this path")
    ap.add_argument("--no-weights", action="store_true")
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text())
    if cfg.get("wallet_password_file"):
        os.environ["BT_WALLET_PASSWORD_FILE"] = cfg["wallet_password_file"]
    wallet = None
    if cfg.get("wallet_name"):
        import bittensor as bt
        wallet = bt.Wallet(name=cfg["wallet_name"],
                           hotkey=cfg.get("validator_hotkey", "validator"),
                           path=cfg["wallet_path"])
    while True:
        seed = args.seed if args.seed is not None else int(time.time())
        # endpoints file may rotate (tunnel URLs): reload miners each round
        if cfg.get("endpoints_file") and Path(cfg["endpoints_file"]).exists():
            cfg["miners"] = json.loads(
                Path(cfg["endpoints_file"]).read_text())["miners"]
        out = run_live_round(seed, [dict(m) for m in cfg["miners"]],
                             wallet=wallet)
        if not args.no_weights and wallet is not None:
            try:
                out["chain"] = maybe_set_weights(cfg, out["weights_by_uid"])
            except Exception as exc:
                out["chain"] = {"error": repr(exc)[:500]}
        out["ts"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        line = json.dumps(out)
        print(line, flush=True)
        if args.log:
            with open(args.log, "a") as fh:
                fh.write(line + "\n")
        if not args.loop_seconds:
            break
        time.sleep(args.loop_seconds)


if __name__ == "__main__":
    main()
