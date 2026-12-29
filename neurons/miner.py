#!/usr/bin/env python3
"""Miner process entrypoint (separate process from the validator)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from redactproof.miner_server import main

if __name__ == "__main__":
    main()
