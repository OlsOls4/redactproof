# Community post drafts — DRAFT ONLY, do not post without Olly's go

Genuine invitation to outside miners. No earnings promise, no
engagement bait, no like/follow exchange. Testnet only.

## X post (single, ~270 chars)

> RedactProof is live on Bittensor testnet (NetUID 816): miners compete to redact synthetic regulated documents where the validator planted the PII — so leak rate is measured, not claimed. Redact-all/copiers earn 0. Outside miners welcome: github.com/OlsOls4/redactproof (testnet, no earnings promise)

## X thread (optional follow-ups)

> 2/ How it works: per-miner document variants + canary identities, signed commit-reveal (copying a reveal is useless — commit window already closed), leak-severity scoring, emissions only above a free keyword-only baseline.
>
> 3/ Honest numbers, per corpus, never blended: public generator ~0.99, held-out families 0.84–0.95 by difficulty, TAB court judgments much lower (different task, reported anyway). Held-out families rotate on a private schedule, so tuning to the public generator decays.
>
> 4/ One-command miner kit + on-ramp (wallet, burn check, ServeAxon, protocol): docs/miner-onramp.md in the repo. Check the registration burn before you register — it floats. Testnet TAO has no value; this is a quality scoreboard while we build toward buyers who pay for measured leak rate.

## Bittensor Discord post (subnet / builders channel)

> **RedactProof — NetUID 816 (testnet) — outside miners welcome**
>
> Auditable PII redaction subnet: the validator generates synthetic
> regulated documents (hospital/legal/insurance/FOI + rotating
> held-out families) with planted ground-truth identities and canaries.
> Miners redact; scoring is leak-severity-weighted span F1 minus
> over-redaction, with fuzzy copy/Sybil adjudication and signed
> commit-reveal. Emissions pay only above a free keyword-only
> baseline — redact-all, redact-nothing, copier and Sybil miners earn
> ~0 (measured, adversarial table in the README).
>
> Current state, honestly: single operator (validator UID 0, honest
> regex UID 1, spaCy NER UID 2, labelled redact-all adversary UID 3),
> weights live on testnet. We want independent miners to try to beat
> the incumbents — especially on held-out families, which rotate on a
> private schedule with difficulty escalation.
>
> Start here: https://github.com/OlsOls4/redactproof —
> `docs/miner-onramp.md` has the one-command kit
> (`./scripts/run_miner.sh`), wallet/faucet steps, ServeAxon, and the
> signed commit protocol. **Check the burn first**
> (`btcli subnet burn-cost 816 --network test`) — it floats.
> Testnet only, tTAO has no value, no earnings promise. Feedback on
> the mechanism (especially ways to game it) very welcome.
