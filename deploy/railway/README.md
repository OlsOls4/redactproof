# RedactProof miners on Railway (single service)

Stable public ingress for the three NetUID 816 testnet miners, replacing
rotating localhost.run tunnels. One Railway service runs a path-prefix
proxy plus all three miners in one container (~250 MB RAM measured):

| URL prefix | UID | Miner | Kind |
|---|---|---|---|
| `/uid1` | 1 | honest-1 | regex honest miner |
| `/uid2` | 2 | ner-1 | spaCy NER + regex |
| `/uid3` | 3 | redact-all | **labelled simulated adversary** |
| `/health` | — | aggregate health | all miners |

Each miner sees bare `POST /commit`, `POST /reveal`, `GET /health`
(prefix stripped by `proxy.py`, headers/body forwarded verbatim, so
btauth/1 signatures over the bare path verify unchanged).

Files: `Dockerfile` (build context = repo root), `start.sh` (starts
miners + proxy, materialises hotkeys from secret env), `proxy.py`.
Repo-root `railway.toml` points Railway at this Dockerfile and sets the
`/health` healthcheck.

## Secrets — env vars only, never committed

Set these in Railway → service → Variables. **Testnet hotkeys only.
Never deploy a coldkey. Never commit these values.**

| Variable | Value | Secret? |
|---|---|---|
| `VALIDATOR_HOTKEY` | SS58 of validator UID 0 | public |
| `MINER1_HOTKEY` | SS58 of miner UID 1 | public |
| `MINER2_HOTKEY` | SS58 of miner UID 2 | public |
| `MINER3_HOTKEY` | SS58 of miner UID 3 | public |
| `MINER1_HOTKEY_JSON_B64` | base64 of miner1 hotkey file | **secret** |
| `MINER2_HOTKEY_JSON_B64` | base64 of miner2 hotkey file | **secret** |
| `MINER3_HOTKEY_JSON_B64` | base64 of miner3 hotkey file | **secret** |
| `REQUIRE_AUTH` | `1` (default when secrets present) | no |

Produce a value locally (do not paste it into chat/repo):
`base64 -w0 <wallet-path>/bittensor-hackathon/hotkeys/miner1`

`start.sh` writes each hotkey to `$WALLET_PATH/bittensor-hackathon/hotkeys/`
(mode 600, tmpfs/ephemeral) and creates **no coldkey**. If secrets are
absent, miners start unsigned/unauthenticated for smoke-testing only and
`/health` shows `signs_commitments: false` — a validator with
`require_signed_commitments=true` scores those 0. Compromise of a hosted
testnet hotkey means testnet miner impersonation only; rotate hotkeys
after judging.

## Railway settings (exact UI steps)

1. Railway dashboard → **New Project → Deploy from GitHub repo** →
   `OlsOls4/redactproof`. (Or Empty Project → New Service → GitHub Repo.)
2. Service → **Settings → Build**: builder Dockerfile,
   Dockerfile path `deploy/railway/Dockerfile`, root directory `/`
   (repo root — `railway.toml` already declares this).
3. Service → **Variables**: add the 8 variables above.
4. Service → **Settings → Networking → Generate Domain** (port: the
   `$PORT` Railway injects; do not hard-code a port).
5. Service → **Settings → Deploy**: healthcheck path `/health`
   (already in `railway.toml`), restart policy On Failure.
6. **App sleeping**: Railway Free sleeps idle services. Either
   (a) enable sleeping and pass the wake test below, or
   (b) disable sleeping / set replicas = 1 always-on if the plan allows
   and usage stays inside included credit. Sleeping is cheaper
   (~$0.10/mo est.) vs always-awake ~$2.70/mo est. (0.25 GB held at
   $10/GB-mo + CPU) — both inside the $5/mo included usage **if** that
   credit is real on the account (Dec-2026 sources conflict $1 vs $5;
   verify in Settings → Billing before relying on it). No card should
   be required on Free; stop if Railway demands one.
7. **Usage cap/alert**: Settings → Billing / Usage → set a usage alert
   (e.g. $3) and, if available, a hard usage limit at/below the
   included credit so the service stops rather than bills. Check
   estimated usage after 24 h.
8. **Resource limits**: cap memory at 512 MB if the UI offers limits
   (measured ~250 MB total; NER miner is the bulk). Do not cap CPU
   below ~0.5 vCPU — NER latency feeds the scoring latency factor.
9. Deploy, then open `https://<domain>/health`: expect `ok: true`,
   three miners, `signs_commitments: true`, `auth: true`.

## Wake-latency test (must pass before cutover)

Commit window is 20 s; any cold start >~15 s fails the round.

1. Leave the service idle ≥15 min (past the sleep threshold).
2. Time the first request:
   `curl -w '%{time_total}\n' https://<domain>/uid1/health`
   and a signed `POST /uid1/commit` from the validator.
3. Pass = commit lands well inside 20 s (target <10 s incl. TLS).
   Repeat once for `/uid2` (spaCy model load is the slow path).
4. If wake fails: disable sleeping (step 6b) and re-check usage, or
   fall back to the tunnel supervisor. Do not cut over on a failed test.

## Cutover (after wake test passes)

1. Validator config: miner `url` → `https://<domain>/uid1|uid2|uid3`,
   keep tunnel URL as `fallback_url`; run one full signed round,
   verify scores + SetWeights on chain, redact-all = 0.
2. Re-serve axons once with the stable ingress IP:443 (path prefix is
   not expressible on chain; canonical URLs live in repo README).
3. Update repo README canonical endpoints + limitations; keep the
   localhost.run supervisor as fallback through winners (26 Jan).
4. After judging: delete the Railway service/variables, rotate miner
   hotkeys.

## Local test (no Docker needed)

```sh
PORT=18080 PYTHON=.venv/bin/python sh deploy/railway/start.sh
curl localhost:18080/health
curl -X POST localhost:18080/uid1/commit -H 'Content-Type: application/json' \
  -d '{"task_id":"t1","doc_type":"foi_email","tier":"narrative","text":"..."}'
curl -X POST localhost:18080/uid1/reveal -H 'Content-Type: application/json' \
  -d '{"task_id":"t1"}'
```

Unsigned locally unless the secret env vars above are set. Docker was
unavailable in the dev VM, so the image build itself is untested;
`start.sh` + `proxy.py` + miners were tested end-to-end locally.
