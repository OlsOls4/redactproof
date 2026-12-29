#!/usr/bin/env bash
# RedactProof one-command miner kit (testnet NetUID 816).
#
# Local smoke test (no wallet, no chain, zero cost):
#   ./scripts/run_miner.sh
#   curl -s localhost:8091/health
#
# Live testnet miner (after registering your hotkey — see
# docs/miner-onramp.md; check the burn first, it floats):
#   btcli subnet burn-cost 816 --network test
#   WALLET_NAME=mywallet WALLET_PATH=~/.bittensor/wallets \
#   WALLET_HOTKEY=miner1 HOTKEY_SS58=<your miner hotkey ss58> \
#   TRUSTED_SENDER=5HGihwDCSDWrAa7dUiyCwGNwtPYoPmvM3DuGvc7LTnVQqMW7 \
#   REQUIRE_AUTH=1 KIND=ner ./scripts/run_miner.sh
#
# Env: MINER_ID KIND(honest|ner|assured-specialist) HOST PORT PYTHON
#      WALLET_NAME WALLET_PATH WALLET_HOTKEY HOTKEY_SS58
#      TRUSTED_SENDER (comma-separated validator hotkeys) REQUIRE_AUTH
set -euo pipefail
cd "$(dirname "$0")/.."

PYTHON="${PYTHON:-python3}"
MINER_ID="${MINER_ID:-miner-1}"
KIND="${KIND:-honest}"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8091}"

"$PYTHON" - <<'PY'
import sys
if sys.version_info < (3, 10):
    sys.exit(f"RedactProof needs Python >= 3.10, got {sys.version}")
PY

if [ "$KIND" = "ner" ]; then
  if ! "$PYTHON" -c "import en_core_web_sm" 2>/dev/null; then
    echo "warning: spaCy en_core_web_sm not importable; NER miner will" >&2
    echo "fall back to regex+code patterns. Install (MIT, ~13 MB):" >&2
    echo "  pip install 'spacy>=3.8,<3.9' <en_core_web_sm release wheel>" >&2
  fi
fi

ARGS=(--miner-id "$MINER_ID" --kind "$KIND" --host "$HOST" --port "$PORT")

if [ -n "${WALLET_NAME:-}" ]; then
  if ! "$PYTHON" -c "import bittensor" 2>/dev/null; then
    echo "error: WALLET_NAME set but 'bittensor' package not importable." >&2
    echo "Commitment signing needs it: pip install bittensor" >&2
    exit 1
  fi
  ARGS+=(--wallet-name "$WALLET_NAME" --wallet-hotkey "${WALLET_HOTKEY:-default}")
  [ -n "${WALLET_PATH:-}" ] && ARGS+=(--wallet-path "$WALLET_PATH")
fi
[ -n "${HOTKEY_SS58:-}" ] && ARGS+=(--hotkey-ss58 "$HOTKEY_SS58")
if [ "${REQUIRE_AUTH:-0}" = "1" ]; then
  if [ -z "${HOTKEY_SS58:-}" ] || [ -z "${TRUSTED_SENDER:-}" ]; then
    echo "error: REQUIRE_AUTH=1 needs HOTKEY_SS58 and TRUSTED_SENDER" >&2
    echo "(validator hotkey; NetUID 816 validator is" >&2
    echo " 5HGihwDCSDWrAa7dUiyCwGNwtPYoPmvM3DuGvc7LTnVQqMW7)" >&2
    exit 1
  fi
  ARGS+=(--require-auth)
  IFS=',' read -ra SENDERS <<< "$TRUSTED_SENDER"
  for s in "${SENDERS[@]}"; do ARGS+=(--trusted-sender "$s"); done
fi

echo "RedactProof miner '$MINER_ID' ($KIND) on $HOST:$PORT — testnet NetUID 816"
echo "Health: curl -s http://$HOST:$PORT/health"
echo "Reminder: testnet only. Registration burn floats — check first:"
echo "  btcli subnet burn-cost 816 --network test"
exec env PYTHONPATH=src "$PYTHON" neurons/miner.py "${ARGS[@]}"
