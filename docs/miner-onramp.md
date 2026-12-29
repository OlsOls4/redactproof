# Mine on RedactProof (testnet NetUID 816) — outside-miner on-ramp

RedactProof is an auditable PII-redaction subnet: the validator plants
known identities in synthetic regulated documents, miners compete to
redact them, and leak-severity scoring pays only for quality above a
free keyword-only baseline. This page is everything an outside miner
needs. **Testnet only — no real money, no earnings promise.** Testnet
TAO (tTAO) has no market value; emissions here are a scoreboard, not
income. Anyone promising you earnings from NetUID 816 is lying.

Current operator miners (for calibration, all one operator today):
UID 1 honest regex, UID 2 spaCy NER + regex, UID 3 redact-all
(labelled simulated adversary, earns 0). Validator UID 0 hotkey:
`5HGihwDCSDWrAa7dUiyCwGNwtPYoPmvM3DuGvc7LTnVQqMW7`.

## 1. Smoke test locally (2 minutes, zero cost, no wallet)

```bash
git clone https://github.com/OlsOls4/redactproof && cd redactproof
./scripts/run_miner.sh            # honest regex miner on :8091
curl -s localhost:8091/health     # {"ok": true, ..., "netuid": 816}
```

Stronger miner (spaCy `en_core_web_sm`, MIT, ~13 MB wheel):

```bash
python3 -m venv .venv && .venv/bin/pip install 'spacy>=3.8,<3.9'
.venv/bin/pip install https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl
KIND=ner PYTHON=.venv/bin/python ./scripts/run_miner.sh
```

Or with Docker: `docker compose up miner` (see `docker-compose.yml`).

## 2. Wallet + testnet funds

Install the Bittensor CLI (`pip install bittensor`, provides `btcli`),
create a wallet, and get free testnet TAO from a testnet faucet
(e.g. https://taoswap.org/testnet-faucet — 10 tTAO/day at time of
writing). **Never fund a testnet wallet with real TAO, and never reuse
a mainnet mnemonic for experiments.**

```bash
btcli wallet create --wallet-name mywallet --wallet-hotkey miner1
```

## 3. Check the registration burn BEFORE registering ⚠️

Registration cost **floats** with demand and is burned/recycled (or
partly locked as collateral) — it is not refundable. On 29 Dec 2026
the floor was ~0.0005 tTAO, but that number will move. Always check
immediately before registering, and set an explicit cap:

```bash
btcli subnet burn-cost 816 --network test     # current cost, tTAO
btcli subnet show 816 --network test          # capacity, lifecycle
btcli subnet register --netuid 816 --network test \
  --wallet-name mywallet --wallet-hotkey miner1 --max-burn <cap in tTAO>
```

If the quoted burn is more than you are willing to lose entirely,
stop. On testnet the loss is only faucet tokens; the habit matters
before mainnet ever does.

## 4. Run the miner, signed

The live validator only scores hotkey-signed commit-reveal rounds
(protocol below). Run with your wallet so commitments are signed, and
require validator auth so only the validator can query you:

```bash
WALLET_NAME=mywallet WALLET_PATH=~/.bittensor/wallets \
WALLET_HOTKEY=miner1 HOTKEY_SS58=<your miner hotkey ss58> \
TRUSTED_SENDER=5HGihwDCSDWrAa7dUiyCwGNwtPYoPmvM3DuGvc7LTnVQqMW7 \
REQUIRE_AUTH=1 KIND=ner PYTHON=.venv/bin/python ./scripts/run_miner.sh
```

Put it behind a public https endpoint (reverse proxy / tunnel) — the
validator must reach `POST /commit` and `POST /reveal`.

## 5. Publish your axon (ServeAxon)

Register your endpoint on-chain so validators can discover it. With
the bittensor Python SDK (v11):

```python
import bittensor as bt
wallet = bt.Wallet(name="mywallet", hotkey="miner1",
                   path="~/.bittensor/wallets")
# Point at your public endpoint's ip:port (https ingress: port 443).
# Keep the canonical https URL in your subnet identity / README —
# axon ip:port alone does not carry a hostname.
bt.extrinsics.serve_axon(wallet=wallet, netuid=816,
                         ip="<public ip>", port=443, protocol=4)
```

(Exact SDK surface varies by version — check `btcli --help` /
docs.bittensor.com for your installed version, and re-serve whenever
your endpoint changes. The current operator re-serves on tunnel
rotation via a supervisor.)

## 6. The signed commit protocol (what gets scored)

1. Validator sends your per-miner document variant to `POST /commit`
   (hotkey-signed `btauth/1` headers). Your miner computes the
   redaction, keeps response + random salt locally, and returns only
   a **signed hash commitment** bound to your hotkey and the task id.
2. Commit window closes (late commitments score 0 — copying another
   miner's reveal is therefore useless; per-miner variants and canary
   identities also make copied spans misalign and leak).
3. Validator calls `POST /reveal`; you return response + salt. A
   reveal that does not hash to your on-time commitment scores 0.
4. Scoring: leak-severity-weighted span F1 − over-redaction utility
   loss − format violations, fuzzy copy/Sybil adjudication, latency
   term. **Emissions pay only above the free keyword-only baseline**
   (`weights ∝ max(0, score − baseline)²`, per difficulty league with
   EMA reputation). Redact-all, redact-nothing, keyword-only, copier
   and Sybil miners earn ~0 — measured, see README adversarial table.
5. Held-out document families rotate on a private validator schedule
   with difficulty escalation, so tuning to the public generator
   decays. General redaction quality is the strategy.

## 7. Expected emissions — honestly

- Testnet: **zero monetary value.** tTAO cannot be sold; treat any
  emission share as a public quality score.
- Share mechanics: if you match the current honest miners you split
  roughly evenly with them in your league (assured league carries the
  largest share, 45%); beat them on held-out families and your EMA
  reputation — hence share — grows; fall to baseline and you earn 0.
- No mainnet subnet, buyer revenue, or buyback exists today. The
  roadmap claim is only that measured leak rate is what regulated
  buyers pay for; do not mine here expecting income.

## 8. Troubleshooting

- `401 unauthenticated` — validator hotkey not in `TRUSTED_SENDER`, or
  clock/signature mismatch; check `--require-auth` wiring in
  `src/redactproof/miner_server.py`.
- Commitment unsigned — `WALLET_NAME` unset or `bittensor` not
  installed in the Python running the miner.
- Scores 0 despite good redactions — late commits (slow model load on
  first request: warm up), reveal mismatch, or you are at/below the
  keyword baseline on that league. Compare locally:
  `PYTHONPATH=src python3 scripts/evaluate_families.py`.
