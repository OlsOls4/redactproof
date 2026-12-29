#!/usr/bin/env python3
"""Single-hostname multi-miner reverse proxy (stdlib only).

Railway gives this service one stable hostname; RedactProof runs three
miners. Path prefixes route to per-miner upstreams and are stripped, so
each miner still sees exactly POST /commit, POST /reveal, GET /health:

    https://<host>/uid1/commit  -> 127.0.0.1:18091/commit  (honest)
    https://<host>/uid2/commit  -> 127.0.0.1:18092/commit  (NER)
    https://<host>/uid3/commit  -> 127.0.0.1:18093/commit  (redact-all,
                                     labelled simulated adversary)
    https://<host>/health       -> aggregate health (all miners)
    https://<host>/             -> service info (same as /health)

Signed-header passthrough: btauth/1 signs (method, bare path "/commit",
body). The validator signs the bare path, not the prefix, so the prefix
MUST be stripped before forwarding; all headers and body bytes are
forwarded verbatim.

ServeAxon caveat: axon is ip:port only, so all three UIDs publish the
same ip:443 and the /uidN prefix is not expressible on chain. Canonical
URLs are documented in the repo README / receipts page.
"""
from __future__ import annotations

import argparse
import http.client
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

DEFAULT_ROUTES = {
    "/uid1": ("127.0.0.1", 18091),
    "/uid2": ("127.0.0.1", 18092),
    "/uid3": ("127.0.0.1", 18093),
}
HOP_BY_HOP = {"host", "connection", "keep-alive", "proxy-connection",
              "transfer-encoding", "te", "trailer", "upgrade",
              "content-length"}


def make_handler(routes: dict[str, tuple[str, int]]):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _send_json(self, code: int, payload: dict) -> None:
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _aggregate_health(self) -> None:
            miners = {}
            for prefix, (host, port) in sorted(routes.items()):
                try:
                    conn = http.client.HTTPConnection(host, port, timeout=5)
                    conn.request("GET", "/health")
                    resp = conn.getresponse()
                    miners[prefix] = json.loads(resp.read())
                    conn.close()
                except Exception as exc:  # upstream down: report, don't hide
                    miners[prefix] = {"ok": False, "error": str(exc)}
            ok = all(m.get("ok") for m in miners.values())
            self._send_json(200 if ok else 503, {
                "ok": ok, "service": "redactproof-miners",
                "netuid": 816, "proxy": "miner-proxy/1",
                "endpoints": {p: f"{p}/commit|/reveal|/health"
                              for p in sorted(routes)},
                "miners": miners})

        def _proxy(self, method: str) -> None:
            parsed = urlparse(self.path)
            if method == "GET" and parsed.path in ("/", "/health"):
                self._aggregate_health()
                return
            for prefix, (host, port) in routes.items():
                if parsed.path == prefix or parsed.path.startswith(prefix + "/"):
                    upstream_path = parsed.path[len(prefix):] or "/"
                    if parsed.query:
                        upstream_path += "?" + parsed.query
                    break
            else:
                self._send_json(404, {"error": "unknown miner prefix",
                                      "prefixes": sorted(routes)})
                return
            length = int(self.headers.get("Content-Length", 0) or 0)
            body = self.rfile.read(length) if length else b""
            headers = {k: v for k, v in self.headers.items()
                       if k.lower() not in HOP_BY_HOP}
            headers["Content-Length"] = str(len(body))
            headers["X-Forwarded-Prefix"] = prefix
            try:
                conn = http.client.HTTPConnection(host, port, timeout=25)
                conn.request(method, upstream_path, body=body,
                             headers=headers)
                resp = conn.getresponse()
                data = resp.read()
                self.send_response(resp.status)
                for k, v in resp.getheaders():
                    if k.lower() not in HOP_BY_HOP:
                        self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                conn.close()
            except Exception as exc:
                self._send_json(502, {"error": f"upstream {prefix}: {exc}"})

        def do_GET(self):  # noqa: N802
            self._proxy("GET")

        def do_POST(self):  # noqa: N802
            self._proxy("POST")

        def log_message(self, *args):
            pass

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--route", action="append", default=[],
                    help="/uid1=127.0.0.1:18091 (repeatable)")
    args = ap.parse_args()
    routes = dict(DEFAULT_ROUTES)
    for spec in args.route:
        prefix, _, target = spec.partition("=")
        host, _, port = target.rpartition(":")
        routes[prefix] = (host, int(port))
    server = ThreadingHTTPServer((args.host, args.port),
                                 make_handler(routes))
    print(f"miner proxy on {args.host}:{args.port} routes={routes}",
          flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
