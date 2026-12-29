"""Mechanism proof tests: honest >> adversaries, by construction."""
import json
import threading
import urllib.request
from http.server import HTTPServer

import pytest

from redactproof.generator import DOC_TYPES, generate_task
from redactproof.miner_server import make_handler
from redactproof.miners import (HonestMiner, RedactAllMiner,
                                RedactNothingMiner, copied_response)
from redactproof.protocol import commitment, verify_commitment
from redactproof.scoring import adjudicate_round, score_response
from redactproof.simulator import run_simulation
from redactproof.types import MinerResponse, Span, apply_redactions


# --- generator -----------------------------------------------------------

def test_determinism_same_seed_same_task():
    a = generate_task(42, "miner-0")
    b = generate_task(42, "miner-0")
    assert a.text == b.text
    assert a.ground_truth == b.ground_truth


def test_variants_differ_but_share_doc_type():
    a = generate_task(42, "miner-0")
    b = generate_task(42, "miner-1")
    assert a.doc_type == b.doc_type
    assert a.text != b.text
    assert a.canary_strings() != b.canary_strings()


@pytest.mark.parametrize("doc_type", DOC_TYPES)
def test_every_doc_type_has_planted_pii_hard_negatives_canary(doc_type):
    task = generate_task(11, "miner-0", doc_type=doc_type)
    assert len(task.ground_truth) >= 8
    assert len(task.hard_negatives) >= 3
    assert len(task.canary_strings()) == 2
    for span in task.ground_truth:
        assert 0 <= span.start < span.end <= len(task.text)
        assert span.text_in(task.text)


def test_miner_view_hides_ground_truth():
    view = generate_task(3, "miner-0").miner_view()
    assert not hasattr(view, "ground_truth")


# --- scoring -------------------------------------------------------------

def _score(miner, seed=7, variant="miner-0"):
    task = generate_task(seed, variant)
    return score_response(task, miner(task.miner_view()))


def test_honest_scores_high_across_seeds():
    scores = [_score(HonestMiner(), seed=s).score for s in range(30)]
    assert sum(scores) / len(scores) > 0.75
    assert min(scores) > 0.55


def test_redact_all_and_nothing_earn_near_zero():
    for seed in range(10):
        assert _score(RedactAllMiner(), seed=seed).score < 0.05
        assert _score(RedactNothingMiner(), seed=seed).score == 0.0


def test_leaking_direct_identifier_costs_more_than_quasi():
    task = generate_task(7, "miner-0")
    honest = HonestMiner()(task.miner_view())
    # Remove the highest-severity span the honest miner found.
    gt_by_text = {s.text_in(task.text): s for s in task.ground_truth}
    direct = max(honest.spans, key=lambda s: s.severity)
    quasi = [s for s in honest.spans if s.label == "QUASI_IDENTIFIER"]
    assert gt_by_text  # sanity
    without_direct = MinerResponse(
        "m", task.task_id,
        apply_redactions(task.text, tuple(s for s in honest.spans if s != direct)),
        tuple(s for s in honest.spans if s != direct))
    base = score_response(task, honest).score
    assert score_response(task, without_direct).score < base - 0.05
    if quasi:
        without_quasi = MinerResponse(
            "m", task.task_id,
            apply_redactions(task.text, tuple(s for s in honest.spans if s != quasi[0])),
            tuple(s for s in honest.spans if s != quasi[0]))
        assert score_response(task, without_direct).score < \
            score_response(task, without_quasi).score


def test_format_tampering_penalised():
    task = generate_task(7, "miner-0")
    honest = HonestMiner()(task.miner_view())
    tampered = MinerResponse("m", task.task_id,
                             honest.redacted_text + " extra", honest.spans)
    assert score_response(task, tampered).format_penalty > 0
    assert score_response(task, tampered).score < score_response(task, honest).score


# --- round adjudication: copy / canary / sybil ---------------------------

def test_copier_earns_near_zero_weight():
    result = run_simulation(rounds=20, seed=7)
    rows = {r["miner"]: r for r in result["leaderboard"]}
    # Three honest-quality miners (honest-1, honest-2, sybil-1 originator)
    # split emissions; every adversary is at ~0.
    assert rows["honest-1"]["mean_emission_weight"] > 0.3
    assert rows["honest-2"]["mean_emission_weight"] > 0.3
    assert rows["keyword-only"]["mean_emission_weight"] < 0.01
    assert rows["jitter-copier"]["mean_emission_weight"] < 0.01
    assert rows["copier"]["mean_emission_weight"] < 0.02
    assert rows["redact-all"]["mean_emission_weight"] < 0.01
    assert rows["redact-nothing"]["mean_emission_weight"] == 0.0
    # Extra Sybil identities earn ~0; the operator total is one honest
    # miner (sybil-1 is the originator), never three.
    for mid in ("sybil-2", "sybil-3"):
        assert rows[mid]["mean_emission_weight"] < 0.02
    sybil_total = sum(rows[m]["mean_emission_weight"]
                      for m in ("sybil-1", "sybil-2", "sybil-3"))
    assert sybil_total < rows["honest-1"]["mean_emission_weight"] * 1.2
    assert rows["honest-1"]["mean_score"] > rows["keyword-only"]["mean_score"] + 0.2


def test_foreign_canary_flags_collusion():
    tasks = {m: generate_task(5, m) for m in ("a", "b")}
    honest_a = HonestMiner("a")(tasks["a"].miner_view())
    # b leaks a's canary identity into its response.
    canary = tasks["a"].canary_strings()[0]
    resp_b = MinerResponse("b", tasks["b"].task_id,
                           honest_a.redacted_text + f" {canary}", honest_a.spans)
    breakdowns, weights = adjudicate_round(tasks, [honest_a, resp_b])
    bd_b = next(b for b in breakdowns if b.miner_id == "b")
    assert "foreign_canary_in_response" in bd_b.flags
    assert weights["b"] == 0.0


def test_weights_sum_to_one():
    result = run_simulation(rounds=5, seed=1)
    total = sum(r["mean_emission_weight"] for r in result["leaderboard"])
    assert total == pytest.approx(1.0, abs=0.01)


# --- commit-reveal --------------------------------------------------------

def test_commit_reveal_roundtrip_and_tamper():
    task = generate_task(9, "miner-0")
    resp = HonestMiner()(task.miner_view())
    c = commitment(resp, "salt-123")
    assert verify_commitment(resp, "salt-123", c)
    tampered = MinerResponse(resp.miner_id, resp.task_id, resp.redacted_text,
                             resp.spans[:-1])
    assert not verify_commitment(tampered, "salt-123", c)
    assert not verify_commitment(resp, "wrong-salt", c)


# --- miner HTTP service ----------------------------------------------------

def test_miner_http_roundtrip():
    server = HTTPServer(("127.0.0.1", 0), make_handler("honest-http"))
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        task = generate_task(13, "miner-0")
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/redact",
            data=json.dumps(task.miner_view().to_dict()).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            payload = json.loads(resp.read())
        parsed = MinerResponse.from_dict(payload)
        assert parsed.miner_id == "honest-http"
        assert score_response(task, parsed).score > 0.55
    finally:
        server.shutdown()


# --- judge probes: jittered copier, perturbed Sybil, honest pair ---------

def _baseline(tasks):
    from redactproof.miners import KeywordOnlyMiner
    return {mid: score_response(
        task, KeywordOnlyMiner("baseline")(task.miner_view())).score
        for mid, task in tasks.items()}


def test_jittered_copier_flagged_and_earns_near_zero():
    """Judge probe 1: +-1 char jittered copy scored 0.397 / 15.6% weight
    before fuzzy adjudication. Now flagged, ~0 weight, across seeds."""
    from redactproof.miners import jittered_copied_response
    flagged = 0
    for seed in range(20):
        tasks = {m: generate_task(seed, m)
                 for m in ("honest-1", "jitter-copier", "honest-2")}
        honest = HonestMiner("honest-1")(tasks["honest-1"].miner_view())
        honest2 = HonestMiner("honest-2")(tasks["honest-2"].miner_view())
        jitter = jittered_copied_response(
            honest, "jitter-copier", tasks["jitter-copier"].miner_view())
        breakdowns, weights = adjudicate_round(
            tasks, [honest, jitter, honest2], baseline_scores=_baseline(tasks))
        bd = {b.miner_id: b for b in breakdowns}
        assert weights["jitter-copier"] < 0.02, (seed, weights)
        assert weights["honest-1"] > 0.3 and weights["honest-2"] > 0.3
        # Independent honest miners are never copy-flagged.
        assert "fuzzy_copy_other_variant" not in bd["honest-1"].flags
        assert "fuzzy_copy_other_variant" not in bd["honest-2"].flags
        if "fuzzy_copy_other_variant" in bd["jitter-copier"].flags:
            flagged += 1
    assert flagged >= 18


def test_perturbed_sybil_duplicate_earns_near_zero():
    """Judge probe: perturbed Sybil duplicate earned 0.307 / 9.9% weight."""
    from redactproof.miners import jittered_copied_response
    for seed in range(10):
        tasks = {m: generate_task(seed, m)
                 for m in ("sybil-1", "sybil-2", "honest-1")}
        origin = HonestMiner("sybil-1")(tasks["sybil-1"].miner_view())
        honest = HonestMiner("honest-1")(tasks["honest-1"].miner_view())
        perturbed = jittered_copied_response(
            origin, "sybil-2", tasks["sybil-2"].miner_view())
        _, weights = adjudicate_round(
            tasks, [origin, perturbed, honest], baseline_scores=_baseline(tasks))
        assert weights["sybil-2"] < 0.02, (seed, weights)
        assert weights["sybil-1"] + weights["sybil-2"] < weights["honest-1"] * 1.3


def test_keyword_only_earns_zero_above_baseline_floor():
    """Judge probe 3: keyword-only leaked names/addresses/DOB yet earned
    13-30% of emissions. Baseline floor + direct-leak gate -> ~0, while
    honest retains the majority against it head-to-head."""
    from redactproof.miners import KeywordOnlyMiner
    for seed in range(10):
        tasks = {m: generate_task(seed, m) for m in ("honest-1", "keyword-only")}
        honest = HonestMiner("honest-1")(tasks["honest-1"].miner_view())
        keyword = KeywordOnlyMiner()(tasks["keyword-only"].miner_view())
        breakdowns, weights = adjudicate_round(
            tasks, [honest, keyword], baseline_scores=_baseline(tasks))
        bd = {b.miner_id: b for b in breakdowns}
        assert bd["keyword-only"].score > 0.3  # raw score is not zero...
        assert weights["keyword-only"] < 0.01  # ...but emissions are
        assert weights["honest-1"] > 0.9
        assert "direct_leak_gate" in bd["keyword-only"].flags


def test_latency_penalty_small_and_monotonic():
    from redactproof.scoring import latency_factor
    assert latency_factor(None) == 1.0
    assert latency_factor(100) == 1.0
    assert latency_factor(250) == 1.0
    assert 0.85 <= latency_factor(8000) < latency_factor(2000) < 1.0
    tasks = {m: generate_task(7, m) for m in ("fast", "slow")}
    fast = HonestMiner("fast")(tasks["fast"].miner_view())
    slow = HonestMiner("slow")(tasks["slow"].miner_view())
    _, weights = adjudicate_round(
        tasks, [fast, slow], baseline_scores=_baseline(tasks),
        latencies_ms={"fast": 50.0, "slow": 8000.0})
    assert weights["fast"] > weights["slow"] > 0


def test_canary_indistinguishable_in_format():
    for seed in range(20):
        task = generate_task(seed, "miner-0")
        for canary in task.canary_strings():
            assert "Canary" not in canary
            assert not canary.startswith("CAN-")
