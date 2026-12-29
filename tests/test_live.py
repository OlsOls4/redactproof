"""Live wiring: miner HTTP kinds + validator round over real HTTP."""
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from redactproof.live_validator import run_live_round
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
        out = run_live_round(7, miners)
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
