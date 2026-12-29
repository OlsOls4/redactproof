"""Live testnet validator for RedactProof NetUID 816.

One round, network-enforced commit-reveal:

1. Commit phase: each miner gets its per-variant task in a difficulty
   tier (structured/narrative/assured league; per-miner ``tier`` in
   config, else the whole field rotates tiers by round seed) via
   hotkey-signed ``POST /commit`` and returns only a signed hash
   commitment. Receipt timestamps are recorded against the commit
   deadline; late commitments score 0.
2. The commit window closes (validator waits it out — no reveal is
   requested before the deadline, so no miner can adapt to another's
   answer).
3. Reveal phase: ``POST /reveal`` collects response+salt; reveals are
   verified against the recorded on-time commitments, then scored /
   adjudicated per tier with the same code as the offline validator.
4. Weights: per-tier EMA reputation (``leagues.LeagueBook`` — newcomer
   ramp, absence decay) combined by tier emission share, then
   ``SetWeights`` on testnet respecting the chain rate limit.

Config is a JSON file (see ``neurons/validator.py --help``); wallet paths
and passwords come from the environment / config file kept outside the
repo, never from committed code. Without bittensor installed the round
still runs against HTTP endpoints and reports ``weights_tx: null``.
"""
from __future__ import annotations

import argparse
import json
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .generator import generate_task
from .leagues import TIERS, TIER_NAMES, LeagueBook, gated_excess
from .miners import KeywordOnlyMiner
from .protocol import CommitRevealCoordinator
from .scoring import adjudicate_round, score_response
from .types import MinerResponse

NETUID = 816


def _post(url: str, path: str, payload: dict, wallet=None,
          receiver_ss58: str = "", timeout: float = 20.0):
    """Hotkey-signed (when wallet configured) JSON POST; (dict, ms)."""
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    if wallet is not None:
        import bittensor as bt
        headers.update(bt.http_auth.sign(
            wallet, method="POST", path=path, body=body,
            receiver_ss58=receiver_ss58 or None))
    req = urllib.request.Request(url.rstrip("/") + path, data=body,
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
        out = json.loads(resp.read())
    return out, (time.perf_counter() - start) * 1000.0


def _warm_miners(miners: list[dict], timeout: float = 45.0) -> dict:
    """GET /health on each primary endpoint before the commit clock
    starts. Stable hosted endpoints (e.g. Railway) can cold-wake
    slower than the commit window (observed 39s first commit vs
    ~1.8s warm, 29 Dec 2026); warming first keeps wake latency out
    of the timed commit phase. Failures are recorded, not fatal —
    commit-phase fallback still applies."""
    def one(m):
        url = m["url"].rstrip("/") + "/health"
        proxies = {k: os.environ[v] for k, v in
                   (("https", "https_proxy"), ("http", "http_proxy"))
                   if os.environ.get(v) and "127.0.0.1" not in url
                   and "localhost" not in url}
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler(proxies))
        start = time.perf_counter()
        try:
            with opener.open(url, timeout=timeout) as resp:
                resp.read()
            return m["miner_id"], {
                "ok": True,
                "latency_ms": round((time.perf_counter() - start) * 1000, 1)}
        except Exception as exc:
            return m["miner_id"], {"ok": False, "error": repr(exc)[:200],
                                   "latency_ms": round(
                                       (time.perf_counter() - start) * 1000, 1)}
    with ThreadPoolExecutor(max_workers=max(1, len(miners))) as pool:
        return dict(pool.map(one, miners))


def query_miner(url: str, task_view: dict, wallet=None,
                receiver_ss58: str = "", timeout: float = 20.0):
    """Legacy POST /redact; returns (MinerResponse, latency_ms)."""
    payload, latency = _post(url, "/redact", task_view, wallet,
                             receiver_ss58, timeout)
    return MinerResponse.from_dict(payload), latency


def _validator_hotkey_ss58(wallet) -> str:
    for attr in ("hotkey_ss58", "ss58_address"):
        value = getattr(wallet, attr, "")
        if value:
            return str(value)
    hotkey = getattr(wallet, "hotkey", None)
    return str(getattr(hotkey, "ss58_address", "") or "")


def _signature_verifier(miners: list[dict], wallet):
    """Verify a miner's signed commitment envelope (btauth/1) and that
    the signer is the registered hotkey for that miner_id."""
    expected = {m["miner_id"]: m.get("hotkey", "") for m in miners}
    self_ss58 = _validator_hotkey_ss58(wallet) if wallet else ""
    # bt.http_auth.verify fails closed unless configure_verifier has
    # registered the trusted sender schemes for this receiver hotkey
    # (no implicit sr25519 fallback). Register every configured miner
    # hotkey (crypto-type code 1 = sr25519) before the first verify,
    # so a standalone validator with require_signed_commitments does
    # not reject — and zero — every miner. Rebuilt per round, so a
    # refreshed miner registry is republished each round.
    trusted_schemes = {hotkey: 1 for hotkey in expected.values() if hotkey}
    configured = False

    def verify(miner_id: str, message: bytes, signature: object) -> bool:
        nonlocal configured
        if not isinstance(signature, dict) or not self_ss58:
            return False
        try:
            import bittensor as bt
            if not configured and trusted_schemes:
                bt.http_auth.configure_verifier(
                    self_ss58, trusted_sender_schemes=trusted_schemes)
                configured = True
            caller = bt.http_auth.verify(
                signature, message, method="POST",
                path="/commit-response", self_hotkey_ss58=self_ss58)
        except Exception:
            return False
        want = expected.get(miner_id, "")
        return not want or caller.hotkey_ss58 == want
    return verify


def _rotation_from_env():
    """Held-out family rotation when the validator operator sets a
    private seed (``REDACTPROOF_ROTATION_SEED``, secret store / env,
    never the repo). Private families optionally from
    ``REDACTPROOF_PRIVATE_FAMILIES``. Unset => public generator."""
    seed = os.environ.get("REDACTPROOF_ROTATION_SEED", "")
    if not seed:
        return None
    from .families import (HELDOUT_FAMILIES, FamilyRotation,
                           load_private_families)
    families = dict(HELDOUT_FAMILIES)
    families.update(load_private_families())
    return FamilyRotation(
        private_seed=seed,
        epoch_rounds=int(os.environ.get("REDACTPROOF_EPOCH_ROUNDS", "50")),
        families=families)


def run_live_round(seed: int, miners: list[dict], wallet=None,
                   league_book: LeagueBook | None = None,
                   commit_window: float = 5.0,
                   reveal_window: float = 15.0,
                   require_signed_commitments: bool = False,
                   rotation=None) -> dict:
    """miners: [{uid, miner_id, url, hotkey, fallback_url?, tier?}]

    ``league_book`` carries per-tier EMA reputation across rounds; the
    live loop keeps one book for the process. Without it, weights are
    the single-round tier-combined weights (labelled in the output).

    ``rotation`` (families.FamilyRotation) switches task generation to
    held-out rotated families; defaults to the env-configured rotation
    (``REDACTPROOF_ROTATION_SEED``) or the public generator.
    """
    if rotation is None:
        rotation = _rotation_from_env()
    rotate_tier = TIER_NAMES[seed % len(TIER_NAMES)]
    tasks, tiers, keys = {}, {}, {}
    for m in miners:
        mid = m["miner_id"]
        tiers[mid] = m.get("tier") or rotate_tier
        keys[mid] = m.get("hotkey") or mid
        if rotation is not None:
            from .families import generate_rotated_task
            tasks[mid] = generate_rotated_task(
                seed, mid, rotation, tier=tiers[mid])
        else:
            tasks[mid] = generate_task(seed, variant_id=mid,
                                       tier=tiers[mid])
    warmup = _warm_miners(miners)
    coordinator = CommitRevealCoordinator(
        commit_window=commit_window, reveal_window=reveal_window,
        started_at=time.monotonic(),
        verify_signature=_signature_verifier(miners, wallet),
        require_signature=require_signed_commitments)
    errors: dict[str, str] = {}
    latencies: dict[str, float] = {}
    queried_via: dict[str, str] = {}

    def commit_one(m: dict):
        mid = m["miner_id"]
        last_exc = None
        # Primary twice (egress proxies drop connections; commit is
        # idempotent per task_id, latest salt wins), then fallback.
        urls = [m["url"], m["url"]] + ([m["fallback_url"]]
                                       if m.get("fallback_url") else [])
        for i, url in enumerate(urls):
            # Cap non-final attempts so a hung endpoint cannot eat
            # the whole window before retry/fallback; warm hosted
            # commits are ~2s, so 12s is generous. Attempts must
            # land by the commit deadline to count.
            budget = max(1.0, coordinator.commit_deadline
                         - time.monotonic())
            if i < len(urls) - 1:
                budget = min(budget, 12.0)
            try:
                payload, lat = _post(
                    url, "/commit", tasks[mid].miner_view().to_dict(),
                    wallet=wallet, receiver_ss58=m.get("hotkey", ""),
                    timeout=budget)
                return mid, url, payload, lat, time.monotonic(), None
            except Exception as exc:  # try fallback within commit phase
                last_exc = exc
        return mid, None, None, 30_000.0, time.monotonic(), last_exc

    with ThreadPoolExecutor(max_workers=max(1, len(miners))) as pool:
        for mid, url, payload, lat, receipt_at, exc in pool.map(
                commit_one, miners):
            latencies[mid] = lat
            if payload is None:
                errors[mid] = f"commit: {exc!r}"[:300]
                continue
            queried_via[mid] = url
            coordinator.commit(
                mid, str(payload.get("task_id", tasks[mid].task_id)),
                str(payload.get("commitment", "")), now=receipt_at,
                signature=payload.get("signature"))

    # Commit window must close before any reveal is requested.
    wait = coordinator.commit_deadline - time.monotonic()
    if wait > 0:
        time.sleep(wait + 0.01)

    def reveal_one(m: dict):
        mid = m["miner_id"]
        rec = coordinator.records.get(mid)
        if rec is None or not rec.accepted:
            return mid, None, None  # late/rejected commit: scores 0
        try:
            payload, _ = _post(queried_via[mid], "/reveal",
                               {"task_id": tasks[mid].task_id},
                               wallet=wallet,
                               receiver_ss58=m.get("hotkey", ""),
                               timeout=reveal_window)
            return mid, payload, time.monotonic()
        except Exception as exc:
            errors[mid] = f"reveal: {exc!r}"[:300]
            return mid, None, time.monotonic()

    responses: dict[str, MinerResponse] = {}
    with ThreadPoolExecutor(max_workers=max(1, len(miners))) as pool:
        for mid, payload, receipt_at in pool.map(reveal_one, miners):
            empty = MinerResponse(mid, tasks[mid].task_id, "", ())
            if payload is None:
                responses[mid] = empty
                continue
            try:
                resp = MinerResponse.from_dict(payload["response"])
                resp = MinerResponse(mid, resp.task_id,
                                     resp.redacted_text, resp.spans)
            except Exception as exc:
                errors[mid] = f"reveal parse: {exc!r}"[:300]
                responses[mid] = empty
                continue
            rec = coordinator.reveal(resp, str(payload.get("salt", "")),
                                     now=receipt_at)
            responses[mid] = resp if (rec is not None
                                      and rec.reveal_valid) else empty

    baseline = {
        mid: score_response(task, KeywordOnlyMiner("baseline")(
            task.miner_view())).score
        for mid, task in tasks.items()}
    breakdowns, instant_tier_weights = [], {}
    excess_by_tier: dict[str, dict[str, float]] = {}
    present_by_tier: dict[str, set[str]] = {}
    for tier in TIER_NAMES:
        mids = [m["miner_id"] for m in miners if tiers[m["miner_id"]] == tier]
        if not mids:
            continue
        tier_breakdowns, tier_weights = adjudicate_round(
            {mid: tasks[mid] for mid in mids},
            [responses[mid] for mid in mids],
            baseline_scores={mid: baseline[mid] for mid in mids},
            latencies_ms={mid: latencies[mid] for mid in mids})
        breakdowns.extend(tier_breakdowns)
        instant_tier_weights[tier] = {keys[mid]: tier_weights[mid]
                                      for mid in mids}
        excess_by_tier[tier] = {}
        present_by_tier[tier] = set()
        for bd in tier_breakdowns:
            mid = bd.miner_id
            bd.detail["tier"] = tier
            rec = coordinator.records.get(mid)
            if rec is not None and rec.reject_reason:
                bd.flags = bd.flags + (f"commit_reveal:{rec.reject_reason}",)
            excess_by_tier[tier][keys[mid]] = gated_excess(
                tier, bd.detail.get("excess_score", 0.0),
                bd.detail.get("direct_leak_rate", 0.0))
            present_by_tier[tier].add(keys[mid])

    tiers_present = set(excess_by_tier)
    if league_book is not None:
        for tier in tiers_present:
            league_book.update_tier(tier, excess_by_tier[tier],
                                    present=present_by_tier[tier])
        combined = league_book.combined_weights(tiers_present)
        weights_mode = "ema_reputation_tier_weighted"
    else:
        live = [t for t in tiers_present
                if sum(instant_tier_weights[t].values()) > 0]
        share_total = sum(TIERS[t]["share"] for t in live) or 1.0
        combined = {}
        for tier in live:
            share = TIERS[tier]["share"] / share_total
            for key, w in instant_tier_weights[tier].items():
                combined[key] = combined.get(key, 0.0) + share * w
        weights_mode = "instant_tier_weighted_no_reputation_book"
    weights = {m["miner_id"]: combined.get(keys[m["miner_id"]], 0.0)
               for m in miners}
    uid_weights = {m["uid"]: round(weights.get(m["miner_id"], 0.0), 6)
                   for m in miners}
    return {
        "round_seed": seed, "netuid": NETUID, "synthetic": True,
        "protocol": "commit-reveal/1 (network-timed)",
        "weights_mode": weights_mode,
        "doc_type": next(iter(tasks.values())).doc_type,
        "tiers": tiers,
        "scores": {bd.miner_id: round(bd.score, 6) for bd in breakdowns},
        "weights_by_miner": {k: round(v, 6) for k, v in weights.items()},
        "weights_by_uid": uid_weights,
        "latencies_ms": {k: round(v, 1) for k, v in latencies.items()},
        "queried_via": {m["miner_id"]: queried_via.get(m["miner_id"])
                        for m in miners},
        "commit_reveal": coordinator.summary(),
        "league_leaderboards": (league_book.leaderboards()
                                if league_book is not None else None),
        "warmup": warmup,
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
    league_book = LeagueBook()  # EMA reputation persists across rounds
    while True:
        seed = args.seed if args.seed is not None else int(time.time())
        # endpoints file may rotate (tunnel URLs): reload miners each round
        if cfg.get("endpoints_file") and Path(cfg["endpoints_file"]).exists():
            cfg["miners"] = json.loads(
                Path(cfg["endpoints_file"]).read_text())["miners"]
        out = run_live_round(
            seed, [dict(m) for m in cfg["miners"]], wallet=wallet,
            league_book=league_book,
            commit_window=float(cfg.get("commit_window_seconds", 5.0)),
            reveal_window=float(cfg.get("reveal_window_seconds", 15.0)),
            require_signed_commitments=bool(
                cfg.get("require_signed_commitments", False)))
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
