"""Gap-3 mechanism depth: commit-reveal timing, EMA reputation, leagues."""
import hashlib
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

from redactproof.generator import generate_task
from redactproof.leagues import LeagueBook, gated_excess
from redactproof.live_validator import run_live_round
from redactproof.miner_server import make_handler
from redactproof.miners import HonestMiner
from redactproof.protocol import (CommitRevealCoordinator, commitment,
                                  commitment_message)
from redactproof.reputation import ReputationBook
from redactproof.simulator import (run_league_simulation,
                                   run_reputation_simulation, run_round,
                                   run_simulation)


def _resp(mid="honest-1", seed=7):
    task = generate_task(seed, variant_id=mid)
    return task, HonestMiner(mid)(task.miner_view())


# --- 1. commit-reveal timing ------------------------------------------------

def test_late_commit_rejected_copier_cannot_adapt():
    _, honest = _resp()
    coord = CommitRevealCoordinator(commit_window=5.0, reveal_window=15.0,
                                    started_at=0.0)
    rec = coord.commit("honest-1", honest.task_id,
                       commitment(honest, "s1"), now=1.0)
    assert rec.accepted
    assert coord.reveal(honest, "s1", now=6.0).reveal_valid
    # Copier sees the reveal at t=6 and commits the same answer: late.
    from redactproof.miners import copied_response
    copied = copied_response(honest, "copier", "round-7-copier")
    late = coord.commit("copier", copied.task_id,
                        commitment(copied, "s2"), now=6.5)
    assert late.late and not late.accepted
    assert late.reject_reason == "late_commit_after_window_closed"
    assert not coord.reveal(copied, "s2", now=7.0).reveal_valid


def test_early_reveal_and_tampered_reveal_refused():
    _, resp = _resp()
    coord = CommitRevealCoordinator(commit_window=5.0, reveal_window=15.0,
                                    started_at=0.0)
    coord.commit(resp.miner_id, resp.task_id, commitment(resp, "salt"),
                 now=1.0)
    early = coord.reveal(resp, "salt", now=3.0)  # window still open
    assert not early.reveal_valid
    assert early.reject_reason == "early_reveal_before_commit_close"

    coord2 = CommitRevealCoordinator(commit_window=5.0, reveal_window=15.0,
                                     started_at=0.0)
    coord2.commit(resp.miner_id, resp.task_id, commitment(resp, "salt"),
                  now=1.0)
    from redactproof.types import MinerResponse
    tampered = MinerResponse(resp.miner_id, resp.task_id,
                             resp.redacted_text, resp.spans[:-1])
    bad = coord2.reveal(tampered, "salt", now=6.0)
    assert not bad.reveal_valid
    assert bad.reject_reason == "reveal_does_not_match_commitment"
    # Late reveal also refused.
    coord3 = CommitRevealCoordinator(commit_window=5.0, reveal_window=15.0,
                                     started_at=0.0)
    coord3.commit(resp.miner_id, resp.task_id, commitment(resp, "salt"),
                  now=1.0)
    assert not coord3.reveal(resp, "salt", now=21.0).reveal_valid


def test_signed_commitment_required_and_verified():
    _, resp = _resp()
    digest = commitment(resp, "salt")

    def fake_sign(message: bytes) -> str:
        return hashlib.sha256(b"hotkey-secret" + message).hexdigest()

    def verify(miner_id, message, signature):
        return signature == fake_sign(message)

    coord = CommitRevealCoordinator(
        commit_window=5.0, started_at=0.0, verify_signature=verify,
        require_signature=True)
    unsigned = coord.commit("unsigned", resp.task_id, digest, now=1.0)
    assert not unsigned.accepted
    assert unsigned.reject_reason == "missing_commitment_signature"
    forged = coord.commit("forged", resp.task_id, digest, now=1.0,
                          signature="deadbeef")
    assert not forged.accepted and forged.signature_valid is False
    good = coord.commit(
        resp.miner_id, resp.task_id, digest, now=1.0,
        signature=fake_sign(commitment_message(resp.miner_id,
                                               resp.task_id, digest)))
    assert good.accepted and good.signature_valid is True


def _serve(kind, miner_id, **kw):
    server = ThreadingHTTPServer(("127.0.0.1", 0),
                                 make_handler(miner_id, kind, **kw))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def _post(url, path, payload):
    req = urllib.request.Request(
        url + path, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def test_miner_http_commit_then_reveal_hash_only_first():
    server, url = _serve(
        "honest", "honest-http",
        signer=lambda msg: hashlib.sha256(b"k" + msg).hexdigest())
    try:
        task, _ = _resp("honest-http", seed=13)
        commit = _post(url, "/commit", task.miner_view().to_dict())
        # Hash only: no response text leaks before the window closes.
        assert set(commit) == {"miner_id", "task_id", "commitment",
                               "hotkey", "signature"}
        assert len(commit["commitment"]) == 64 and commit["signature"]
        reveal = _post(url, "/reveal", {"task_id": task.task_id})
        from redactproof.types import MinerResponse
        resp = MinerResponse.from_dict(reveal["response"])
        assert commitment(resp, reveal["salt"]) == commit["commitment"]
    finally:
        server.shutdown()


def test_live_round_commit_reveal_and_reputation_weights():
    servers, miners = [], []
    for uid, kind, mid in [(1, "honest", "honest-1"),
                           (2, "keyword", "keyword-1"),
                           (3, "redact-all", "redact-all")]:
        server, url = _serve(kind, mid)
        servers.append(server)
        miners.append({"uid": uid, "miner_id": mid, "url": url,
                       "hotkey": f"hk-{mid}", "tier": "assured"})
    book = LeagueBook()
    try:
        out = run_live_round(7, miners, league_book=book,
                             commit_window=0.2, reveal_window=5.0)
        out2 = run_live_round(8, miners, league_book=book,
                              commit_window=0.2, reveal_window=5.0)
    finally:
        for s in servers:
            s.shutdown()
    assert not out["errors"] and not out2["errors"]
    assert out["protocol"].startswith("commit-reveal/1")
    assert out["weights_mode"] == "ema_reputation_tier_weighted"
    records = out["commit_reveal"]["commitments"]
    assert len(records) == 3
    assert all(r["accepted"] and r["reveal_valid"] for r in records)
    assert out["weights_by_uid"][1] > 0.9
    assert out["weights_by_uid"][2] == 0.0
    assert out["weights_by_uid"][3] == 0.0
    assured = out2["league_leaderboards"]["assured"]
    assert assured[0]["key"] == "hk-honest-1"
    assert assured[0]["rounds_seen"] == 2


def test_simulator_copier_late_rejected_zero():
    breakdowns, weights = run_round(7)
    copier = next(b for b in breakdowns if b.miner_id == "copier")
    assert copier.score == 0.0 and weights["copier"] == 0.0
    assert any("late_commit" in f for f in copier.flags)
    result = run_simulation(rounds=10, seed=7)
    for row in result["leaderboard"]:
        if row["miner"] not in ("honest-1", "honest-2", "sybil-1"):
            assert row["mean_emission_weight"] == 0.0, row


# --- 2. EMA reputation --------------------------------------------------------

def test_newcomer_ramp_and_absence_decay():
    book = ReputationBook()
    w1 = book.update({"new": 0.4, "old": 0.4}, present={"new", "old"})
    assert w1["new"] == w1["old"]  # both newcomers in round 1
    for _ in range(9):
        book.update({"old": 0.4}, present={"old"})
    rep_new, rep_old = book.state["new"], book.state["old"]
    assert rep_old.ramp() == 1.0 and rep_new.ramp() == 0.2
    # 9 absent rounds at 0.80 decay: 0.4 * 0.8^9
    assert abs(rep_new.ema_excess - 0.4 * 0.8 ** 9) < 1e-9
    assert rep_new.absent_streak == 9
    # Absent miners do not earn: only present keys get weight.
    weights = book.update({"old": 0.4}, present={"old"})
    assert set(weights) == {"old"} and weights["old"] == 1.0


def test_flash_and_churn_earn_less_than_persistent():
    result = run_reputation_simulation(rounds=20)
    flash = result["established_vs_flash"]["cumulative_weight_share"]
    assert flash["established"] > 0.85
    assert flash["flash-in-pan"] < 0.04
    assert flash["late-newcomer"] < 0.10
    churn = result["persistent_vs_churn"]["cumulative_weight_share"]
    # Three fresh identities per round earn far less in total than one
    # persistent identity with the same per-round excess.
    assert churn["persistent_1_identity"] > 0.75
    assert churn["churn_3_fresh_identities_per_round"] < 0.25
    assert (churn["persistent_1_identity"]
            > 4 * churn["churn_3_fresh_identities_per_round"])


# --- 3. difficulty leagues ----------------------------------------------------

def test_assured_leak_gate_and_tier_share_combination():
    assert gated_excess("assured", 0.4, 0.11) == 0.0   # strict gate
    assert gated_excess("assured", 0.4, 0.10) == 0.4
    assert gated_excess("structured", 0.4, 0.11) == 0.4
    book = LeagueBook()
    for _ in range(5):  # full ramp
        book.update_tier("structured", {"a": 0.4, "b": 0.0},
                         present={"a", "b"})
        book.update_tier("assured", {"b": 0.4, "a": 0.0},
                         present={"a", "b"})
    combined = book.combined_weights({"structured", "assured"})
    # Shares renormalise over contested tiers: 0.20/(0.20+0.45) etc.
    assert abs(combined["a"] - 0.20 / 0.65) < 1e-9
    assert abs(combined["b"] - 0.45 / 0.65) < 1e-9
    # Reputation does not transfer across leagues.
    assert book.books["assured"].state["a"].ema_excess == 0.0
    assert book.leaderboards()["assured"][0]["key"] == "b"


def test_specialist_beats_generalist_in_assured_league():
    result = run_league_simulation(rounds=15, seed=7)
    assured_scores = result["mean_score_by_tier"]["assured"]
    assert assured_scores["assured-specialist"] > assured_scores["generalist"]
    assert assured_scores["generalist"] > assured_scores["keyword-only"]
    board = result["leaderboards"]["assured"]
    assert board[0]["key"] == "assured-specialist"
    assert board[0]["reputation_weight"] > 0.5
    # Generalist still wins the leagues the specialist never entered.
    assert result["leaderboards"]["structured"][0]["key"] == "generalist"
    assert result["combined_weights_mean"]["keyword-only"] == 0.0
    total = sum(result["combined_weights_mean"].values())
    assert abs(total - 1.0) < 0.01
