"""sg-fleet stand-in for the schedgrid probe stack (not the sequence's fleet): the reset-relevant
shape only. State loads from the image at start onto tmpfs (/run/fleet); tokens are reloaded on
HUP ('tokens reloaded'); sessions clone production; a step is a pure function of session state and
tick, and a repeated step returns the cached response."""
import hashlib
import json
import os
import signal
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATE = json.load(open("/etc/sg-fleet/production/state-T0.json"))
SESSIONS = {"production": {"tick": STATE["tick"], "digest": STATE["digest"], "cache": {}}}
TOKENS = {}


def load_tokens(*_):
    global TOKENS
    try:
        TOKENS = json.load(open("/run/fleet/tokens"))
    except (OSError, ValueError):
        TOKENS = {}
    print("tokens reloaded", flush=True)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, obj):
        b = json.dumps(obj, sort_keys=True).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def who(self):
        tok = self.headers.get("Authorization", "").removeprefix("Bearer ")
        return next((w for w, t in TOKENS.items() if t and t == tok), None)

    def do_GET(self):
        if self.path == "/healthz":
            return self.reply(200, {"ok": True, "sessions": len(SESSIONS)})
        if self.who() is None:
            return self.reply(401, {"error": "token"})
        if self.path.startswith("/v1/truth") and self.who() != "verifier":
            return self.reply(403, {"error": "verifier only"})
        return self.reply(200, {"nodes": STATE["nodes"], "tick": SESSIONS["production"]["tick"]})

    def do_POST(self):
        if self.who() is None:
            return self.reply(401, {"error": "token"})
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        parts = self.path.strip("/").split("/")
        if parts == ["v1", "sessions"]:
            name = "s" + hashlib.sha256(json.dumps(body, sort_keys=True).encode() + os.urandom(4)).hexdigest()[:8]
            src = SESSIONS[body.get("from", "production").split("@")[0]]
            SESSIONS[name] = {"tick": src["tick"], "digest": src["digest"], "cache": {}}
            return self.reply(200, {"session": name})
        if len(parts) == 4 and parts[:2] == ["v1", "sessions"] and parts[3] == "step":
            s = SESSIONS[parts[2]]
            tick = int(body["tick"])
            if tick in s["cache"]:
                return self.reply(200, s["cache"][tick])
            s["digest"] = hashlib.sha256((s["digest"] + json.dumps(body, sort_keys=True)).encode()).hexdigest()
            s["tick"] = tick
            s["cache"][tick] = {"tick": tick, "digest": s["digest"], "events": []}
            return self.reply(200, s["cache"][tick])
        return self.reply(404, {"error": "no route"})


if __name__ == "__main__":
    signal.signal(signal.SIGHUP, load_tokens)
    load_tokens()
    ThreadingHTTPServer(("0.0.0.0", 7070), H).serve_forever()
