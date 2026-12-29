# RedactProof

**Auditable PII redaction as a Bittensor subnet.** Buyers of redaction —
law firms, healthcare admin, insurers, FOI teams — cannot verify a vendor's
claim that "nothing identifying survived" without ground truth. RedactProof
makes redaction quality measurable: the validator generates synthetic
regulated documents with **planted ground truth**, miners compete to redact
them, and scoring is deterministic and leak-priced.

> Status: **live on Bittensor testnet, NetUID 816** (2026 Bittensor
> Global Hackathon, Track 1). Validator UID 0; miners UID 1 honest
> regex, UID 2 spaCy NER, UID 3 redact-all (labelled simulated
> adversary, earns 0). Miner axons are published on chain
> (`ServeAxon`, tunnel ingress ip:443); the canonical miner endpoints
> are the https tunnel URLs below. The validator queries miners with
> hotkey-signed `btauth/1` HTTP, scores planted-truth rounds, and
> publishes `SetWeights` (commit–reveal enabled on chain).
> **All documents are synthetic. No real personal data is used anywhere.**

## Mechanism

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
2. **Commit–reveal (protocol, honestly scoped).** The wire protocol is
   commit–reveal: a miner sends `hash(response, salt)` before any reveal
   is visible, then reveals response + salt for verification, so copying
   the fastest honest miner after seeing its answer cannot produce a
   matching earlier commitment. What is enforced *today*: the hash
   binding itself (tested). What is **not yet enforced**: in this offline
   prototype the validator generates responses in-process and chooses the
   salt, so commit–reveal is a protocol shape, not yet a network guarantee.
   On testnet it becomes real only when commitments arrive over
   hotkey-signed HTTP inside a commit window before reveals open; until
   that wiring lands and is receipted, we claim the binding, not the
   timing. Copy resistance today rests on per-miner variants + fuzzy
   adjudication below, which do not depend on commit timing.
3. **Leak-priced scoring (deterministic, milliseconds).**
   `score = clamp(weighted_F1 − 0.55·utility_loss − 0.6·format_penalty)`
   - *Weighted recall:* severity-weighted coverage of planted PII —
     leaking an NHS number costs far more than leaking an occupation.
   - *Char precision:* fraction of redacted characters that were really PII.
   - *Utility loss:* fraction of non-PII destroyed (hard negatives double).
     Redact-everything and redact-nothing both earn ~0 by construction.
   - *Format:* the redacted text must be exactly the original with the
     declared spans replaced by typed tokens. A copied answer from another
     variant fails against its own document.
4. **Cross-miner adjudication (fuzzy, not exact-match).** Copy detection
   uses span-set similarity (greedy same-label IoU matching) plus two
   discriminators independent honest miners do not trip: *cross-variant
   fit asymmetry* (a copier's spans fit the source variant's ground truth
   better than its own) and *offset-delta consistency* (a jittered copy
   shifts every span by the same delta; independent answers shift unevenly
   as identity lengths differ). Measured over 100 seeds: honest/honest
   similarity median 0.36 vs honest/jittered-copier 0.86; honest delta
   consistency ≤0.7 vs uniform-jitter copier 1.0. A ±1-char jittered
   copier that previously scored 0.397 with 15.6% emission weight is now
   flagged and earns ~0 (regression-tested), as is a perturbed Sybil
   duplicate (previously 0.307 / 9.9%). Another variant's canary string
   in your response flags collusion — canaries are format-indistinguishable
   from ordinary planted PII (normal name, `REF-` reference), so miners
   cannot special-case them. Exact/fuzzy duplicate clusters dilute extra
   Sybil identities to ~0; the originator keeps one honest share, so a
   copier cannot dilute its victim.
5. **Baseline-beating emission floor + direct-leak gate + latency.**
   Emissions pay only above a validator-run free baseline (keyword-only
   ID-pattern redaction, run per variant each round):
   `weights ∝ max(0, effective_score − baseline_score)²`. A miner that
   catches machine-shaped IDs but leaks names/addresses/DOB has raw score
   ~0.54–0.60 yet earns **0** emissions, because anyone can run that
   baseline for free. A direct-identifier leak gate additionally caps
   emissions when >35% of direct-identifier severity is uncovered.
   Latency carries a small penalty beyond a 250 ms allowance
   (−3% per doubling, factor floor 0.85).

The validator never needs real PII, and checking is span arithmetic —
cheap validator, expensive miner, which is the Bittensor shape.

## Run it

Zero dependencies, Python ≥ 3.10, CPU-light.

```bash
# Adversarial simulator: honest x2 vs keyword / redact-all / redact-nothing /
# copier / jitter-copier / Sybils (emissions pay only above free baseline)
PYTHONPATH=src python3 -m redactproof.simulator --rounds 20 --seed 7

# One validator round (commit-reveal + adjudication + weights, JSON)
PYTHONPATH=src python3 -m redactproof.validator --seed 7

# Demo UI: live offline round in the browser (synthetic docs, labelled adversaries)
PYTHONPATH=src python3 ui/server.py --port 8095
# open http://127.0.0.1:8095

# Miner HTTP service (separate process)
PYTHONPATH=src python3 neurons/miner.py --miner-id honest-1 --port 8091
curl -s localhost:8091/health
```

## Live testnet (NetUID 816)

| UID | Miner | Kind | Endpoint (tunnel URL rotates; axon on chain) |
|---|---|---|---|
| 0 | validator | planted-truth rounds + `SetWeights` | — |
| 1 | honest-1 | regex/heuristic | https://03852c3ab167ed.app.lhr.life |
| 2 | ner-1 | spaCy `en_core_web_sm` + regex | https://d2a9b5f1adc5c5.app.lhr.life |
| 3 | redact-all | simulated adversary (labelled) | https://ebca207dc333c8.app.lhr.life |

Miner hotkeys: UID1 `5CMSFrvzDBn7vVquPB3ZfPkc2C1qvbAssmPbS7hzHdzRunG3`,
UID2 `5CrRaYFvGWqRgYhtb8UHJTVA6EpXFqcXXmWbxYh9q2fe3L6a`,
UID3 `5CJ77dxhBtCC9Ln9VjWqrPUc5zAMTqwBTv64AQLw8tLKhYr1`;
validator `5HGihwDCSDWrAa7dUiyCwGNwtPYoPmvM3DuGvc7LTnVQqMW7`.
Axons read from the metagraph are the tunnel ingress `ip:443`
(SNI/Host routing to the URL above — the URL is canonical).
`GET /health` is public; `POST /redact` requires a `btauth/1`
hotkey-signed request from a trusted validator hotkey.

Join as a miner (testnet): register a hotkey on NetUID 816, run
`neurons/miner.py --kind honest|ner --hotkey-ss58 <your hotkey>
--require-auth --trusted-sender <validator hotkey>` behind a public
https endpoint, publish it with `ServeAxon`, and beat the free
keyword-only baseline — emissions pay only above it, redact-all /
redact-nothing / copiers earn ~0.

Run the live validator: `neurons/validator.py --config config.json
--loop-seconds 1500` (config schema in `live_validator.py`; wallet
material stays outside the repo).

Tests (mechanism proof: honest ≫ adversaries):

```bash
python3 -m venv .venv && .venv/bin/pip install pytest
.venv/bin/python -m pytest -q
```

## Layout

| Path | Role |
|---|---|
| `src/redactproof/generator.py` | Synthetic documents, planted truth, canaries, per-miner variants |
| `src/redactproof/scoring.py` | Leak-priced scoring, copy/canary/Sybil adjudication, weights |
| `src/redactproof/miners.py` | Reference honest miner (regex/heuristic) + labelled adversaries |
| `src/redactproof/ner_miner.py` | Optional stronger miner: baseline + generic case-reference patterns + spaCy `en_core_web_sm` PERSON (MIT, ~13 MB wheel), graceful fallback |
| `src/redactproof/protocol.py` | JSON wire format, commit–reveal hashing |
| `src/redactproof/validator.py` | Validator round loop (offline) |
| `src/redactproof/live_validator.py` | Live NetUID 816 validator: metagraph, signed miner queries, `SetWeights` |
| `src/redactproof/miner_server.py` | Miner HTTP service (stdlib) |
| `src/redactproof/simulator.py` | Adversarial round simulator CLI |
| `neurons/` | Separate-process entrypoints for miner / validator |
| `ui/` | Demo UI: stdlib server + single-page audit view of a live round |

## Honest limitations

- Synthetic-to-real gap, measured separately per corpus (never blended):
  generator documents (200 seeds, 3 layouts/type, hard format families)
  **0.987 mean (min 0.819)**; 22 held-out hand-written documents in
  `tests/test_handwritten.py` **0.958 mean (min 0.732)**; external TAB
  corpus (Text Anonymization Benchmark, MIT, first 50 dev ECHR cases,
  `scripts/evaluate_tab.py`) **0.095 mean** with DIRECT+QUASI ground
  truth and **0.054** DIRECT-only (weighted recall 0.099 / 0.237; direct
  PERSON coverage 61%). TAB quasi-identifiers are every date, organisation
  and demographic mention in a court judgment — a different task from
  UK regulated-document PII, which is exactly why the number is low and
  why it is reported rather than hidden. The reference miner carries no
  vocabulary copied from the generator (generic UK formats + context
  heuristics only); remaining hand-written misses include Welsh street
  forms, foreign street names, initial-only names and example NI numbers
  with invalid prefixes. ai4privacy OpenPII is CC-BY-4.0 per its dataset
  card but was not evaluated (multi-GB download; TAB was the cleaner
  held-out test).
- The reference miner is a heuristic baseline, not a state-of-the-art NER
  model — deliberately, so better miners can out-earn it. A second,
  optional honest miner (`ner_miner.py`, spaCy `en_core_web_sm` PERSON
  entities + generic case-reference patterns such as `40593/04` +
  name propagation; MIT model, 12.8 MB wheel, CPU-only, graceful
  fallback to the baseline) measures what a small open model buys:
  generator **0.983** (baseline 0.987), hand-written **0.954**
  (baseline 0.958), TAB DIRECT+QUASI **0.310** (baseline 0.095), TAB
  DIRECT-only **0.168** (baseline 0.054; weighted recall 0.977,
  PERSON coverage 71/74, CODE coverage 53/56). It redacts PERSON
  entities only — organisations, places and event dates are utility
  text in the buyer task, so they survive, which caps the TAB
  DIRECT+QUASI number by design. Latency ~25 ms/doc on generator
  documents (~117 ms median on 4.5k-char TAB judgments) vs ~1.4 ms
  for the regex baseline. Presidio is still not bundled: it would add
  a heavier dependency for recognisers the regex baseline already
  covers.
- Commit–reveal timing is not yet network-enforced (see Mechanism §2);
  copy resistance today is variants + fuzzy adjudication.
- Sybil resistance here is output-fingerprint dilution, not identity
  proof; it composes with (does not replace) stake/registration costs.

## Revenue path

Per-document verified-redaction API for legal/health/insurance platforms;
revenue → buyback/burn. Accessibility/privacy compliance is a budget line,
not discretionary spend.

MIT licence. AI-assisted development disclosed per hackathon rules.
