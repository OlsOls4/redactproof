#!/bin/sh
# RedactProof miners on Railway: 3 miners + path-prefix proxy, one service.
#
# Signing material comes ONLY from platform secret env vars at runtime.
# NEVER commit keys, NEVER bake them into the image, NEVER deploy a
# coldkey. Testnet miner hotkeys only; rotate after judging.
#
# Required for signed production mode (see README.md in this directory):
#   VALIDATOR_HOTKEY        SS58 (public) of validator UID 0
#   MINER1_HOTKEY           SS58 (public) of miner UID 1
#   MINER2_HOTKEY           SS58 (public) of miner UID 2
#   MINER3_HOTKEY           SS58 (public) of miner UID 3
#   MINER1_HOTKEY_JSON_B64  base64 of the bittensor hotkey file (secret)
#   MINER2_HOTKEY_JSON_B64  ditto for miner2
#   MINER3_HOTKEY_JSON_B64  ditto for miner3
# Optional:
#   PORT                    set by Railway (default 8080)
#   WALLET_PATH             materialisation dir (default /tmp/wallets)
#   REQUIRE_AUTH            1 (default when secrets present) / 0
#
# If signing secrets are absent the miners still start UNSIGNED and
# unauthenticated, and /health shows signs_commitments=false. That mode
# is for smoke-testing the deploy only: a validator configured with
# require_signed_commitments=true will score unsigned miners 0.
set -eu

PORT="${PORT:-8080}"
WALLET_PATH="${WALLET_PATH:-/tmp/wallets}"
WALLET_NAME="bittensor-hackathon"
PY="${PYTHON:-python3}"
cd "$(dirname "$0")/../.."

materialise_hotkey() {
  # $1 = hotkey name, $2 = base64 env value (may be empty)
  if [ -n "$2" ]; then
    mkdir -p "$WALLET_PATH/$WALLET_NAME/hotkeys"
    printf '%s' "$2" | base64 -d > "$WALLET_PATH/$WALLET_NAME/hotkeys/$1"
    chmod 600 "$WALLET_PATH/$WALLET_NAME/hotkeys/$1"
    echo "hotkey $1 materialised from secret env (testnet only)"
  fi
}
materialise_hotkey miner1 "${MINER1_HOTKEY_JSON_B64:-}"
materialise_hotkey miner2 "${MINER2_HOTKEY_JSON_B64:-}"
materialise_hotkey miner3 "${MINER3_HOTKEY_JSON_B64:-}"
# Deliberately no coldkey directory is created or expected.

SIGNED=0
if [ -n "${VALIDATOR_HOTKEY:-}" ] && [ -n "${MINER1_HOTKEY:-}" ] \
   && [ -n "${MINER2_HOTKEY:-}" ] && [ -n "${MINER3_HOTKEY:-}" ] \
   && [ -f "$WALLET_PATH/$WALLET_NAME/hotkeys/miner1" ] \
   && [ -f "$WALLET_PATH/$WALLET_NAME/hotkeys/miner2" ] \
   && [ -f "$WALLET_PATH/$WALLET_NAME/hotkeys/miner3" ]; then
  SIGNED=1
fi
REQUIRE_AUTH="${REQUIRE_AUTH:-$SIGNED}"
if [ "$SIGNED" != "1" ]; then
  echo "WARNING: signing secrets incomplete - miners UNSIGNED, smoke-test mode only"
  REQUIRE_AUTH=0
fi

start_miner() {
  # $1 id, $2 kind, $3 port, $4 ss58, $5 hotkey name
  if [ "$SIGNED" = "1" ]; then
    AUTH=""
    [ "$REQUIRE_AUTH" = "1" ] && AUTH="--require-auth"
    "$PY" neurons/miner.py --miner-id "$1" --kind "$2" \
      --host 127.0.0.1 --port "$3" \
      --hotkey-ss58 "$4" $AUTH \
      --trusted-sender "$VALIDATOR_HOTKEY" \
      --wallet-name "$WALLET_NAME" --wallet-path "$WALLET_PATH" \
      --wallet-hotkey "$5" &
  else
    "$PY" neurons/miner.py --miner-id "$1" --kind "$2" \
      --host 127.0.0.1 --port "$3" &
  fi
}

# UID 3 is a labelled simulated adversary (redact-all), kept on the live
# subnet to prove adversarial miners earn 0 weight.
start_miner honest-1   honest     18091 "${MINER1_HOTKEY:-}" miner1
start_miner ner-1      ner        18092 "${MINER2_HOTKEY:-}" miner2
start_miner redact-all redact-all 18093 "${MINER3_HOTKEY:-}" miner3

# Fail fast if a miner died on startup (e.g. bad secret format).
sleep 3
for p in 18091 18092 18093; do
  "$PY" -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:$p/health', timeout=5)" \
    || { echo "miner on port $p failed health check"; exit 1; }
done
echo "all miners healthy; starting proxy on port $PORT (signed=$SIGNED require_auth=$REQUIRE_AUTH)"
exec "$PY" deploy/railway/proxy.py --host 0.0.0.0 --port "$PORT"
