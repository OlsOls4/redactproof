"""Live wiring: miner HTTP kinds + validator round over real HTTP."""
import json
import sys
import threading
import types
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from redactproof.live_validator import _signature_verifier, run_live_round
from redactproof.miner_server import build_miner, make_handler
from redactproof.types import TaskView


def _serve(kind, miner_id):
    server = ThreadingHTTPServer(("127.0.0.1", 0),
                                 make_handler(miner_id, kind))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def test_miner_kinds():
    task = TaskView("t1", "hospital_discharge",
                    "Patient Jane Doe, NHS 123 456 7881, dob 3 May 1980.")
    for kind in ("honest", "keyword", "redact-all", "redact-nothing"):
        resp = build_miner(kind, kind)(task)
        assert resp.miner_id == kind
    assert "Jane Doe" not in build_miner("honest", "h")(task).redacted_text
    with pytest.raises(ValueError):
        build_miner("nope", "x")


def test_health_and_live_round_over_http():
    servers, miners = [], []
    for uid, kind, mid in [(1, "honest", "honest-1"),
                           (2, "keyword", "keyword-1"),
                           (3, "redact-all", "redact-all")]:
        server, url = _serve(kind, mid)
        servers.append(server)
        miners.append({"uid": uid, "miner_id": mid, "url": url,
                       "hotkey": ""})
    try:
        with urllib.request.urlopen(miners[0]["url"] + "/health") as r:
            health = json.loads(r.read())
        assert health["ok"] and health["netuid"] == 816
        out = run_live_round(7, miners, commit_window=0.2, reveal_window=5.0)
    finally:
        for s in servers:
            s.shutdown()
    assert out["netuid"] == 816 and not out["errors"]
    assert out["scores"]["honest-1"] > 0.8
    assert out["weights_by_uid"][1] > 0.9
    assert out["weights_by_uid"][2] == 0.0
    assert out["weights_by_uid"][3] == 0.0


def test_auth_fails_closed_without_trusted_senders():
    with pytest.raises(Exception):
        make_handler("m", "honest", hotkey_ss58="5Fake", require_auth=True)


def _fake_bittensor():
    """btauth/1 stand-in with the real fail-closed contract: verify()
    raises until configure_verifier registers trusted sender schemes
    for the receiver hotkey (no implicit sr25519 fallback)."""
    calls = []

    def configure_verifier(self_hotkey_ss58, *, trusted_sender_schemes):
        calls.append(("configure_verifier", self_hotkey_ss58,
                      dict(trusted_sender_schemes)))

    def verify(signature, message, *, method, path, self_hotkey_ss58):
        calls.append(("verify", self_hotkey_ss58))
        configured = [c for c in calls if c[0] == "configure_verifier"
                      and c[1] == self_hotkey_ss58]
        if not configured or signature.get("hotkey_ss58") not in \
                configured[-1][2]:
            raise RuntimeError("unconfigured/unknown sender: BadSignature")
        return types.SimpleNamespace(
            hotkey_ss58=signature["hotkey_ss58"])

    def sign(wallet, *, method, path, body, receiver_ss58=None):
        return {}

    http_auth = types.SimpleNamespace(
        configure_verifier=configure_verifier, verify=verify, sign=sign)
    return types.SimpleNamespace(http_auth=http_auth), calls


def test_signature_verifier_configures_miner_hotkeys_before_verify(
        monkeypatch):
    """Regression: standalone validator must call configure_verifier
    for registered miner hotkeys, else every signed commitment is
    rejected and every miner scores 0."""
    fake_bt, calls = _fake_bittensor()
    monkeypatch.setitem(sys.modules, "bittensor", fake_bt)
    wallet = types.SimpleNamespace(hotkey_ss58="5ValidatorHotkey")
    miners = [{"miner_id": "honest-1", "hotkey": "5MinerOne"},
              {"miner_id": "honest-2", "hotkey": "5MinerTwo"},
              {"miner_id": "unregistered", "hotkey": ""}]
    verify = _signature_verifier(miners, wallet)
    assert verify("honest-1", b"msg", {"hotkey_ss58": "5MinerOne"})
    # Configured once, before the first verify, sr25519 (code 1) for
    # each registered miner hotkey; blank hotkeys excluded.
    assert calls[0] == ("configure_verifier", "5ValidatorHotkey",
                        {"5MinerOne": 1, "5MinerTwo": 1})
    assert verify("honest-2", b"msg", {"hotkey_ss58": "5MinerTwo"})
    assert [c[0] for c in calls].count("configure_verifier") == 1
    # A signer that is not the registered hotkey for that miner_id,
    # and an unregistered signer, are still rejected.
    assert not verify("honest-1", b"msg", {"hotkey_ss58": "5MinerTwo"})
    assert not verify("honest-1", b"msg", {"hotkey_ss58": "5Stranger"})


def test_live_round_require_signed_commitments_not_zeroed(monkeypatch):
    """End-to-end regression over HTTP: with signed commitments
    required, the honest miner must score (not be zeroed by an
    unconfigured verifier)."""
    fake_bt, calls = _fake_bittensor()
    monkeypatch.setitem(sys.modules, "bittensor", fake_bt)
    servers, miners = [], []
    for uid, kind, mid, hotkey in [
            (1, "honest", "honest-1", "5MinerOne"),
            (2, "keyword", "keyword-1", "5MinerTwo")]:
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            make_handler(mid, kind, hotkey_ss58=hotkey,
                         signer=lambda msg, h=hotkey:
                         {"hotkey_ss58": h}))
        threading.Thread(target=server.serve_forever,
                         daemon=True).start()
        servers.append(server)
        miners.append({"uid": uid, "miner_id": mid,
                       "url": f"http://127.0.0.1:{server.server_address[1]}",
                       "hotkey": hotkey})
    wallet = types.SimpleNamespace(hotkey_ss58="5ValidatorHotkey")
    try:
        out = run_live_round(7, miners, wallet=wallet,
                             commit_window=0.2, reveal_window=5.0,
                             require_signed_commitments=True)
    finally:
        for s in servers:
            s.shutdown()
    assert not out["errors"]
    assert ("configure_verifier", "5ValidatorHotkey",
            {"5MinerOne": 1, "5MinerTwo": 1}) in calls
    records = out["commit_reveal"]["commitments"]
    assert all(r["signature_valid"] for r in records), records
    assert out["scores"]["honest-1"] > 0.8
    assert out["weights_by_uid"][1] > 0.9
    assert out["weights_by_uid"][2] == 0.0
