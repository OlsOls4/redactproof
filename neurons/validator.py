#!/usr/bin/env python3
"""Validator entrypoint.

Offline demo round (no config):
    python neurons/validator.py --seed 7

Live testnet NetUID 816 (signed miner queries + SetWeights):
    python neurons/validator.py --config /path/to/validator-config.json \
        --loop-seconds 1500 --log rounds.jsonl

Config JSON keys: miners [{uid, miner_id, url, hotkey, fallback_url}],
endpoints_file (optional, reloaded each round as tunnel URLs rotate),
wallet_name, wallet_path, validator_hotkey, validator_uid,
wallet_password_file, chain_endpoint (default ws://127.0.0.1:9945 —
point at a public testnet endpoint or a local relay).
Wallet material stays outside the repo; never commit it.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

if __name__ == "__main__":
    if "--config" in sys.argv:
        from redactproof.live_validator import main
    else:
        from redactproof.validator import main
    main()
