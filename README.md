# RedactProof — auditable PII redaction subnet

**Redaction quality, measured in public every round — not claimed in a sales deck.**

- **Live on Bittensor testnet: NetUID 816** (validator UID 0, miners UID 1–3,
  weights revealed on chain, redact-all adversary at 0)
- **Demo video (71s, real UI):** https://youtu.be/aHTUutEVkJM
- **HackQuest project:** https://www.hackquest.io/projects/RedactProof
- **Track:** 2026 Bittensor Global Hackathon, Track 1 (Build a Subnet)
- **All documents are synthetic. No real personal data is used anywhere.**
  Adversarial miners are simulated and labelled as such.

## The problem: redaction is a credence good

Every organisation that discloses documents — hospitals answering
subject-access requests (DSARs), councils answering FOI requests, law
firms exchanging bundles, insurers sharing claim files — faces the same
unanswerable question: *did anything identifying survive the redaction?*
The buyer cannot tell without ground truth they don't have, so today they
buy a vendor's promise.

Detection itself is nearly free (see costed comparison below): open-source
Presidio costs nothing to license — and its own documentation warns there
is **no guarantee it will find all sensitive information** — while cloud
PII APIs charge fractions of a cent per page. Yet specialist redaction
tools charge up to €0.50/page, because buyers are not paying for
detection. They are paying for **assurance**, and assurance is exactly
what a single vendor marking its own homework cannot prove.

The downside is priced by regulators and breach reports, not by us: UK
GDPR higher maximum fine is £17.5m or 4% of worldwide turnover (ICO
fining guidance, 18 Mar 2024); NHS suppliers must publish a DSPT
assessment annually (contractual); HIPAA de-identification requires
documenting residual identifiability risk. IBM's Cost of a Data Breach
2025 puts the average healthcare breach at $7.42m — downside context,
not a per-leak expected value, and we don't claim otherwise.

## The mechanism: planted truth, leak-priced scoring

RedactProof turns redaction into a measured market. The validator
generates synthetic regulated documents with **planted ground truth** —
known identities, hard negatives that must be preserved, and a canary
identity unique to each miner's variant — so quality is scored exactly,
deterministically, in milliseconds, with no real patient or client data
ever needed for auditing. Miners compete to redact; emissions pay only
for measured quality above a free baseline.

```mermaid
flowchart LR
    V[Validator UID 0<br/>generates synthetic doc<br/>planted PII + hard negatives<br/>+ per-miner canary variant]
    V -->|signed btauth/1 query<br/>own variant per miner| M1[Miner UID 1<br/>regex/heuristic]
    V -->|signed btauth/1 query| M2[Miner UID 2<br/>spaCy NER + regex]
    V -->|signed btauth/1 query| M3[Miner UID 3<br/>redact-all<br/>labelled adversary]
    M1 --> S[Leak-priced scoring<br/>severity-weighted span F1<br/>- utility loss - format penalty<br/>fuzzy copy/Sybil adjudication<br/>baseline-beating emission floor]
    M2 --> S
    M3 --> S
    S --> W[SetWeights on chain<br/>commit-reveal<br/>adversaries earn 0]
    S --> R[Audit receipt for buyer<br/>measured leak rate by severity<br/>utility preserved, leaderboard]
```

Why this is the Bittensor shape: the validator is cheap (span arithmetic
against planted truth), the miner is expensive (the best redaction model
wins), and specialisation axes are natural — document type, jurisdiction,
language, latency. No single vendor's model is trusted; the audit runs
continuously, in public, every round.

Scoring in one line:
`score = clamp(weighted_F1 − 0.55·utility_loss − 0.6·format_penalty)`,
then `weights ∝ max(0, effective_score − free_baseline_score)²`.
Leaking an NHS number costs far more than leaking an occupation;
destroying the document's usefulness (redact-all) and leaking everything
(redact-nothing) both earn ~0 by construction; a miner that only catches
machine-shaped IDs earns 0 emissions because anyone can run that
baseline for free. Full mechanism detail below.

## Live testnet receipts (NetUID 816, 29 Dec 2026)

| Receipt | On-chain evidence |
|---|---|
| Subnet created | NetUID **816**, block **8766501**, extrinsic `8766501-0006`, registration price 1.0 tTAO |
| Subnet started | `StartCall` extrinsic `8766511-0006` |
| Validator | UID **0**, hotkey `5HGihwDCSDWrAa7dUiyCwGNwtPYoPmvM3DuGvc7LTnVQqMW7` |
| Miner UID 1 | honest regex/heuristic, hotkey `5CMSFrvzDBn7vVquPB3ZfPkc2C1qvbAssmPbS7hzHdzRunG3` |
| Miner UID 2 | spaCy `en_core_web_sm` NER + regex, hotkey `5CrRaYFvGWqRgYhtb8UHJTVA6EpXFqcXXmWbxYh9q2fe3L6a` |
| Miner UID 3 | redact-all, **labelled simulated adversary**, hotkey `5CJ77dxhBtCC9Ln9VjWqrPUc5zAMTqwBTv64AQLw8tLKhYr1` |
| Miner endpoints | Stable Railway deployment (redaction HTTP API): `https://redactproof-api-production.up.railway.app/uid1` \| `/uid2` \| `/uid3` (`GET /health` public). Localhost.run tunnels to local miners are commit-phase fallback only |
| Miner axons | `ServeAxon` published for UID 1–3 at Railway ingress `153.52.255.28:443` (UID 3 block 8767209, UID 2 block 8767214, UID 1 extrinsic `8767244-0006`; axon cannot express `/uidN` path prefixes, canonical endpoint is the https URL above; supervisor re-serves if ingress IP changes) |
| Miner queries | Validator queries Railway miners over HTTPS commit–reveal; Railway miners run unsigned (`auth: false`, no hotkey material hosted), so commitments are hash-timing-enforced with identity by configured endpoint + UID registry. Tunnel fallback miners require hotkey-signed `btauth/1` and sign commitments |
| Weights set | `SetWeights` extrinsic `8766716-0007`, commit–reveal enabled (tempo 360) |
| Weights revealed | by block **8766781**: **UID 1 = 0.537, UID 2 = 0.463, UID 3 = 0** — honest miners split emissions, redact-all earns nothing |
| Public signed round | seed 8162028 via public tunnel URLs: honest 1.0 / NER 1.0 / redact-all 0.0, weights 0.457 / 0.543 / 0 |
| Railway round | 29 Dec 13:33 UTC via Railway endpoints: honest 1.0 / NER 1.0 / redact-all 0.0, EMA weights UID 1 = 0.596 / UID 2 = 0.404 / UID 3 = 0, commit latencies 1.6–1.7 s warm (cold first commit observed 39 s, so validator health-warms endpoints before the commit clock starts); `SetWeights` rate-limit-skipped that round (80/100 blocks), next loop round submits |

A supervisor keeps relay + local fallback miners + tunnels + validator
loop (25-min rounds) running with restart-on-exit, health-warms the
Railway endpoints before each commit window, retries a dropped primary
commit once, falls back to tunnel miners within the commit phase, and
re-publishes axons if the Railway ingress IP changes. Honest caveat: this is a single-operator testnet deployment
hours-to-days old, not a decentralised mainnet — see Limitations.

## Measured scores — per corpus, never blended

Reference miners scored against planted/annotated ground truth. The
generator number is *not* the generalisation number; that is why all
three corpora are reported separately.

| Corpus | Regex miner (UID 1) | NER miner (UID 2) | Notes |
|---|---|---|---|
| Generator documents, 200 seeds, 3 layouts/doc type | **0.987** mean (min 0.819) | **0.983** | Synthetic, planted truth; format families incl. hyphenated/Irish/Welsh names, ordinal/year-only DOB, `+44 (0)` phones, NI/passport |
| Held-out hand-written documents, 22 docs (`tests/test_handwritten.py`) | **0.958** mean (min 0.732) | **0.954** | Written independently of the generator; the honest generalisation number for UK-style documents |
| External TAB corpus, first 50 dev ECHR cases (MIT, `scripts/evaluate_tab.py`) DIRECT+QUASI | **0.095** | **0.310** | TAB quasi-identifiers = every date/org/demographic in a court judgment — a different task from UK regulated-document PII; orgs/places/event dates are utility text in our buyer task and survive by design, capping this number |
| TAB DIRECT-only | **0.054** (weighted recall 0.237, PERSON coverage 61%) | **0.168** (weighted recall **0.977**, PERSON 71/74, CODE 53/56) | The NER miner (spaCy PERSON + generic case-reference patterns + name propagation, MIT model, 12.8 MB, CPU-only) is what a small open model buys |
| Held-out generator families, 200 docs/difficulty (`scripts/evaluate_families.py`) | **0.951 / 0.908 / 0.844** at difficulty 0/1/2 | **0.947 / 0.930 / 0.896** | Four document families absent from the public generator (school safeguarding, tenancy deposit, payroll, custody log), rotated on a private validator schedule (`families.py`); difficulty 2 = initial-only names, spaced IDs, informal notes. Keyword-only baseline: 0.534 / 0.534 / 0.413 |
| External TAB corpus, full dev set 127 cases, DIRECT+QUASI / DIRECT-only | **0.092 / 0.050** | **0.308 / 0.136** (DIRECT weighted recall **0.977**, PERSON 229/237, CODE 147/150) | Whole TAB dev split, not a 50-case sample; same task-mismatch caveat as above |
| External ai4privacy OpenPII, 200 English validation rows (CC-BY-4.0 card, `scripts/evaluate_openpii.py`) | **0.378** (weighted recall 0.342) | **0.423** (weighted recall 0.389) | Short synthetic sentences, any-date/any-city labels, non-UK ID formats — a generalisation probe, not the buyer task. EMAIL 22/22 both miners; NAME 170/302 regex, 196/302 NER. Keyword-only 0.065 |

Latency: ~1.4 ms/doc regex, ~25 ms/doc NER on generator documents
(~117 ms median on 4.5k-char TAB judgments). 63 tests pass
(`.venv/bin/python -m pytest -q`).

**Generator arms race:** because the public generator is open source,
the validator rotates held-out document families on a private-seed
schedule (HMAC-derived per epoch, publishable seed commitment for
audit) with difficulty escalation — high-reputation miners get harder
documents sooner. Bundled families are open examples; production
validators load private families from outside the repo
(`REDACTPROOF_PRIVATE_FAMILIES`, seed via `REDACTPROOF_ROTATION_SEED`).
Miners are never told which family a task came from.

## Adversarial proof (simulator, 20 rounds, seed 7)

Reproduce: `PYTHONPATH=src python3 -m redactproof.simulator --rounds 20 --seed 7`
(synthetic documents, adversarial miners labelled, simulated
commit-reveal timing, EMA reputation weights; tiers rotate by round).

| Miner | Score | Weighted recall | Utility loss | Instant weight | EMA weight |
|---|---|---|---|---|---|
| sybil-1 (originator) | 0.9982 | 0.9964 | 0.0000 | 0.3341 | 0.3340 |
| honest-2 | 0.9978 | 0.9958 | 0.0000 | 0.3341 | 0.3339 |
| honest-1 | 0.9969 | 0.9939 | 0.0000 | 0.3318 | 0.3321 |
| keyword-only (free baseline quality) | 0.5879 | 0.4192 | 0.0000 | **0.0000** | **0.0000** |
| redact-all | 0.0000 | 0.6407 | 1.0000 | **0.0000** | **0.0000** |
| redact-nothing | 0.0000 | 0.0000 | 0.0000 | **0.0000** | **0.0000** |
| copier (waits for reveal, commits late) | 0.0000 | 0.0000 | 0.0000 | **0.0000** | **0.0000** |
| jitter-copier (±1 char, commits on time) | 0.0271 | 0.6502 | 0.1857 | **0.0000** | **0.0000** |
| sybil-2 / sybil-3 (duplicates) | 0.0019 / 0.0013 | ~0.51–0.57 | ~0.15–0.16 | **0.0000** | **0.0000** |

The copier is now stopped by timing before adjudication: it waits for
the honest reveal, so its commitment arrives after the commit window
closes and is rejected (`late_commit_after_window_closed`, score 0).
Copy/Sybil adjudication for on-time collusion is fuzzy, not exact-match: span-set IoU
similarity + cross-variant fit asymmetry + offset-delta consistency
(measured over 100 seeds: honest/honest similarity median 0.36 vs
honest/jittered-copier 0.86). A jittered copier that once took 15.6% of
emissions is now flagged and earns ~0, regression-tested. Another
variant's canary in your response flags collusion; canaries are
format-indistinguishable from ordinary planted PII. Duplicate clusters
dilute extra Sybil identities to ~0 while the originator keeps one
honest share, so a copier cannot dilute its victim.

## Buyer economics: sell the proof, not the redaction

Desk research, prices checked 29 Dec 2026. Assumptions labelled:
1 page ≈ 3,000 characters; 10,000 pages/month example. No traction,
pilots or demand are claimed — none exist yet.

| Option | Cost/page | 10k pages/mo | What the buyer gets / lacks |
|---|---|---|---|
| Presidio (open source, MIT) | ~$0 + ops | ops only | Detection SDK; explicitly no guarantee of finding all sensitive info; no audit, no SLA, you own the recognisers |
| AWS Comprehend DetectPiiEntities | $0.003 | $30 | Managed PII spans; no leak-rate audit; data leaves to AWS |
| Google Sensitive Data Protection | ~$0.000014 | ~$0.14 | Cheapest meter; no per-doc-type error guarantee |
| Small legal/health tools | $0.025–0.09 | $250–900 | Upload UI, audit log; accuracy vendor-claimed, not independently measured |
| Specialist DSAR redaction (Pritect Veil) | €0.16–0.50 | ~€1,600–5,000 | Subject-aware DSAR workflow; still single-vendor trust |
| Seat suites (CaseGuard) | $279/user/mo | volume-dependent | Workstation for law enforcement/health |
| Manual review (labelled scenario: 5 min/page @ £30/hr) | £2.50 | £25,000 | Human judgement; slow, inconsistent, itself a leak surface |
| **RedactProof (proposed)** | **$0.05 / $0.10 / $0.25** | **$500–2,500** | Redaction **+ audit receipt**: measured leak rate by severity, utility preserved, miner leaderboard that produced it |

Reading: cloud APIs win raw detection by 30–1000×, so a subnet selling
"redaction" loses. Specialist tools prove buyers already pay 50–150× the
API price for workflow and audit trail. RedactProof prices inside that
proven band and differentiates on the one thing none of them publish: a
measured, adversarially tested leak rate.

**Proposed tiers** (pricing proposal, not traction):
Tier 1 structured documents (forms/claims) **$0.05/page**;
Tier 2 narrative clinical/legal **$0.10/page**;
Tier 3 assured (dual-miner consensus + human-review queue) **$0.25/page**;
language/jurisdiction packs as miner specialisations.

**Wedge:** UK DSAR/FOI disclosure bundles (public sector + NHS admin)
and mid-size law firms — per-page pricing is already normalised there,
and the audit receipt is compliance evidence (GDPR accountability, NHS
DSPT assurance, HIPAA expert-determination support; it does not by
itself confer HIPAA Safe Harbor).

**Revenue → token:** buyers pay per accepted page; miners are paid per
accepted page, validators for audit rounds, and a subnet treasury share
funds alpha **buyback/burn**, so external revenue — not emissions
alone — supports the token. Adjacent anonymisation/masking markets are
estimated at $1–2B and growing double-digits (commercial report
estimates, graded low-confidence; RedactProof needs only a sliver:
DSAR/FOI/clinical disclosure at specialist per-page prices).

## Run a miner or validator in 3 commands

Zero dependencies for the core, Python ≥ 3.10, CPU-light.

```bash
# 1. Adversarial simulator (honest vs labelled adversaries, EMA weights)
PYTHONPATH=src python3 -m redactproof.simulator --rounds 20 --seed 7
#    + flash/churn reputation scenarios and difficulty-league simulation
PYTHONPATH=src python3 -m redactproof.simulator --leagues --reputation

# 2. Miner HTTP service (kind: honest | ner | assured-specialist | keyword |
#    redact-all | redact-nothing); /commit + /reveal protocol
PYTHONPATH=src python3 neurons/miner.py --miner-id honest-1 --kind honest --port 8091
curl -s localhost:8091/health

# 3. One validator round (commit-reveal + adjudication + weights, JSON)
PYTHONPATH=src python3 neurons/validator.py --seed 7
```

Join NetUID 816 as a miner (testnet): one-command kit
`./scripts/run_miner.sh` (or `docker compose up miner`); full on-ramp
in [`docs/miner-onramp.md`](docs/miner-onramp.md) — wallet/faucet,
**check the floating registration burn first**
(`btcli subnet burn-cost 816 --network test`), signed commit protocol,
`ServeAxon`, and honest expected emissions (testnet: no monetary
value, no earnings promise). Beat the free keyword-only baseline —
emissions pay only above it.

Live validator: `neurons/validator.py --config config.json
--loop-seconds 1500` (config schema in `live_validator.py`; wallet
material stays outside the repo, never committed).

Demo UI (live offline round in the browser, synthetic docs, labelled
adversaries): `PYTHONPATH=src python3 ui/server.py --port 8095`, open
http://127.0.0.1:8095.

## Honest limitations

- **Synthetic-to-real gap.** Audit rounds use synthetic planted PII;
  real documents are messier (scans, handwriting, narrative
  quasi-identifiers). Measured per corpus above, never blended — the
  TAB number is low partly by task design and is reported, not hidden.
  Closing the gap needs licensed corpora and buyer-side validation.
- **Anonymous-miner trust gap (the big one).** Sending regulated
  documents to anonymous miners is a non-starter for real buyers today.
  RedactProof is the *measurement layer first, delivery layer second*:
  audit rounds never need real data. Production roadmap: vetted miners
  under DPA/BAA, data residency, buyer-side routing so raw text stays
  with the buyer where possible, encryption/TEE patterns for consented
  workloads, dual-miner consensus + human review at the assured tier.
  This is a design direction, not a shipped production privacy system.
- **Single operator.** One operator currently runs the validator and
  all three miners. Primary miner endpoints are now a stable Railway
  deployment (unsigned, see receipts) with rotating-tunnel local miners
  as fallback; the validator still runs from one VM/supervisor.
  Independent miners/validators are the next durability step. No
  outside miner or validator yet — join instructions above.
- **Commit–reveal timing is enforced on the live HTTP path**
  (Mechanism §2); the offline validator/simulator drive the same
  coordinator on a simulated clock and label it simulated. Signed
  commitments need the miner running with a signing wallet and
  validator config `require_signed_commitments: true`; the Railway
  primary miners deliberately host no hotkey material, so live config
  is `require_signed_commitments: false` — hash-commit timing is still
  enforced and identity is by endpoint + UID registry, while tunnel
  fallback miners sign. EMA reputation state is persisted to a state
  file by the live validator wrapper across restarts.
- **Generator saturation.** The generator is public, so miners can
  train on it. Mitigation path: held-out generator families rotated by
  the validator, difficulty escalation keyed to miner scores.
- **Sybil resistance is output-fingerprint dilution**, not identity
  proof; it composes with stake/registration costs, doesn't replace them.
- **No demand evidence.** No pilots, LOIs or paying buyers; pricing is a
  proposal anchored to published specialist prices. Regulated
  procurement is slow (quarters, assurance-heavy) — GTM honesty cuts
  both ways and we state it.

## Mechanism detail

1. **Task generation (validator).** Each round, every miner receives its
   own variant of a synthetic document (hospital discharge, legal letter,
   insurance claim, FOI email; three layouts per type — letter, tabular,
   terse/OCR-ish notes) with planted PII (names incl. hyphenated/Irish/
   Welsh forms, NHS-like IDs, NI/passport numbers, addresses, DOB in
   ordinal/abbreviated/year-only forms, `+44 (0)…` phones, account
   numbers, quasi-identifiers), hard negatives that must be preserved
   (diagnoses, drugs and doses, hospitals, event dates, money amounts,
   statutory references), and a canary identity unique to that variant.
   Layout and format difficulty are per-round, identities per-variant, so
   variants are comparable and copying misaligns.
2. **Commit–reveal, network-enforced.** Live protocol is two-phase
   (`miner_server` `/commit` + `/reveal`, `live_validator`): the miner
   computes its response, keeps response + random salt locally, and
   returns only `hash(response, salt)` bound to miner/task id and —
   with a signing wallet configured — signed with its hotkey
   (`bittensor.http_auth`, verified against the registered hotkey).
   The validator records receipt timestamps against a commit deadline
   (default 5 s), waits the window out, and only then requests
   reveals. Late commitments score 0; early/late reveals and reveals
   not hashing to the on-time commitment are rejected. A copier cannot
   wait for an honest reveal and adapt — its commitment slot has
   closed before any answer is visible. Offline mode drives the same
   `CommitRevealCoordinator` on a simulated clock, labelled simulated.
   Legacy `POST /redact` is diagnostics-only and not scored live.
3. **Leak-priced scoring (deterministic, milliseconds).**
   `score = clamp(weighted_F1 − 0.55·utility_loss − 0.6·format_penalty)`
   — severity-weighted recall of planted PII, char precision, utility
   loss (hard negatives double), and exact format reconstruction (a
   copied answer from another variant fails against its own document).
4. **Cross-miner adjudication (fuzzy).** Span-set IoU similarity +
   cross-variant fit asymmetry + offset-delta consistency; canary
   collusion flags; duplicate-cluster dilution with originator
   protection. Numbers in Adversarial proof above.
5. **Baseline-beating emission floor + direct-leak gate + latency.**
   `weights ∝ max(0, effective − baseline)²` against a validator-run
   free keyword baseline per variant; >35% of direct-identifier
   severity uncovered caps emissions; latency penalty beyond 250 ms
   (−3% per doubling, factor floor 0.85).

6. **EMA reputation across rounds.** Emissions follow sustained
   quality: each hotkey carries an EMA (α=0.30) of its per-round excess
   over the free baseline, weights ∝ reputation-excess². Newcomer ramp
   `min(1, rounds_seen/5)`; absence decays EMA ×0.80/round and absent
   miners earn nothing while away. Measured (equal excess 0.40 when
   present, 20 rounds, `--reputation`): established miner 0.908
   cumulative weight share vs one-round flash-in-the-pan 0.025 and
   last-5-rounds newcomer 0.067; three fresh Sybil identities per
   round take 0.165 combined vs 0.835 for one persistent identity —
   churn restarts the ramp every round.
7. **Difficulty leagues.** Structured (tabular/form, 20% of
   emissions), narrative (letter, 35%) and assured (terse/OCR-ish,
   45%, strict leak gate: excess void above 10% direct-identifier
   leak) tiers across all four document types — mirroring the buyer
   price tiers above. Reputation/leaderboards are per hotkey per
   tier; shares renormalise over contested tiers. The reference
   assured specialist (honest + functional-mailbox preservation, the
   utility leak costing generalists most on terse public-sector
   notes) beats the generalist in its league over 30 simulated rounds
   (`--leagues`): assured score 1.000 vs 0.965, assured reputation
   weight 0.577 vs 0.423, while earning nothing elsewhere (combined
   mean weight 0.242 vs generalist 0.759, keyword-only 0).

The validator never needs real PII, and checking is span arithmetic —
cheap validator, expensive miner.

## Layout

| Path | Role |
|---|---|
| `src/redactproof/generator.py` | Synthetic documents, planted truth, canaries, per-miner variants |
| `src/redactproof/scoring.py` | Leak-priced scoring, copy/canary/Sybil adjudication, weights |
| `src/redactproof/miners.py` | Reference honest miner (regex/heuristic) + labelled adversaries |
| `src/redactproof/ner_miner.py` | Optional stronger miner: baseline + case-reference patterns + spaCy `en_core_web_sm` PERSON (MIT, ~13 MB), graceful fallback |
| `src/redactproof/protocol.py` | JSON wire format, signed commit–reveal timing coordinator |
| `src/redactproof/reputation.py` | Cross-round EMA reputation: newcomer ramp, absence decay |
| `src/redactproof/leagues.py` | Difficulty leagues: tier shares, leak gates, per-tier leaderboards |
| `src/redactproof/validator.py` | Validator round loop (offline) |
| `src/redactproof/live_validator.py` | Live NetUID 816 validator: network-timed commit–reveal, per-tier EMA weights, `SetWeights` |
| `src/redactproof/miner_server.py` | Miner HTTP service: `/commit` (signed hash) + `/reveal`, legacy `/redact` |
| `src/redactproof/simulator.py` | Adversarial round simulator CLI |
| `neurons/` | Separate-process entrypoints for miner / validator |
| `ui/` | Demo UI: stdlib server + single-page audit view of a live round |
| `scripts/evaluate_tab.py` | External TAB corpus evaluation (corpus not redistributed) |
| `tests/` | 52 tests incl. hand-written held-out set, adversarial and mechanism-depth regressions |

Tests: `python3 -m venv .venv && .venv/bin/pip install pytest &&
.venv/bin/python -m pytest -q`

## Licence & disclosure

MIT licence (see `LICENSE`). Built for the 2026 Bittensor Global
Hackathon (Track 1) starting 29 Dec 2026; no pre-existing project.
AI-assisted development disclosed per hackathon rules. All documents
synthetic; no real personal data anywhere; adversarial miners simulated
and labelled; pricing/market figures are desk research and proposals,
not traction.
