#!/usr/bin/env python3
"""Miner entrypoint (separate process from the validator).

Honest regex miner:   python neurons/miner.py --kind honest --port 8091
NER miner:            python neurons/miner.py --kind ner --port 8092
Simulated adversary:  python neurons/miner.py --kind redact-all --port 8093

Live testnet NetUID 816: add --hotkey-ss58 <miner hotkey> --require-auth
--trusted-sender <validator hotkey> (repeatable) so only hotkey-signed
btauth/1 requests are served, and publish the endpoint with ServeAxon.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from redactproof.miner_server import main

if __name__ == "__main__":
    main()
