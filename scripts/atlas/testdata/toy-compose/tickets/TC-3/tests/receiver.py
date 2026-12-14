"""The graders' frozen warehouse receiver (run by shelf_helpers.Receiver as `shelfgrader`).

    receiver.py <port> <log file>

Records every POST as one JSON line {"path", "body"} in the log file and answers 202, except for
a body whose sku contains "-down-", which it answers 503: the warehouse is down for that one.
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, LOG = int(sys.argv[1]), sys.argv[2]


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802 - http.server's name
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode(errors="replace")
        with open(LOG, "a", encoding="utf-8") as out:
            out.write(json.dumps({"path": self.path, "body": body}) + "\n")
        self.send_response(503 if "-down-" in body else 202)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
