"""An example webhook receiver using only the standard library and sdk/python/relaysig.

It verifies each request, skips deliveries it has seen, answers 204 at once and processes the event
on a worker thread. Run: RELAY_WEBHOOK_SECRET=whsec_... python3 receiver.py
"""

import os
import queue
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "python", "relaysig"))

from relaysig import SignatureError, Verifier  # noqa: E402

SECRET = os.environ.get("RELAY_WEBHOOK_SECRET")
WORK: "queue.Queue[tuple[str, str, bytes]]" = queue.Queue(maxsize=1024)
SEEN: dict[str, float] = {}
SEEN_LOCK = threading.Lock()


def first_time(delivery_id: str) -> bool:
    now = time.time()
    with SEEN_LOCK:
        for k in [k for k, at in SEEN.items() if now - at > 86400]:
            del SEEN[k]
        if delivery_id in SEEN:
            return False
        SEEN[delivery_id] = now
        return True


def worker():
    while True:
        delivery, typ, body = WORK.get()
        print("processing %s (%s, %d bytes)" % (delivery, typ, len(body)), flush=True)


class Handler(BaseHTTPRequestHandler):
    verifier = None

    def do_POST(self):
        if self.path != "/hooks":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(min(length, 1 << 20))
        try:
            self.verifier.verify(list(self.headers.items()), body)
        except SignatureError as e:
            self.send_response(401)
            self.end_headers()
            self.wfile.write(str(e).encode())
            return
        delivery = self.headers.get("X-Relay-Delivery", "")
        if first_time(delivery):
            try:
                WORK.put_nowait((delivery, self.headers.get("X-Relay-Event-Type", ""), body))
            except queue.Full:
                self.send_response(503)
                self.end_headers()
                return
        self.send_response(204)
        self.end_headers()

    def log_message(self, fmt, *args):
        pass


def main():
    if not SECRET:
        sys.exit("RELAY_WEBHOOK_SECRET is required")
    Handler.verifier = Verifier([SECRET])
    threading.Thread(target=worker, daemon=True).start()
    addr = os.environ.get("RECEIVER_ADDR", "127.0.0.1:8085")
    host, port = addr.rsplit(":", 1)
    print("receiving on http://%s/hooks" % addr, flush=True)
    ThreadingHTTPServer((host, int(port)), Handler).serve_forever()


if __name__ == "__main__":
    main()
