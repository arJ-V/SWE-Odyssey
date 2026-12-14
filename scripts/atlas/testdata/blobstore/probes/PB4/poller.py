"""PB4: poll GET /_blob/ready every 10 ms and print each change of state with a monotonic
timestamp, so the orchestrator can measure every outage a restart causes."""

import http.client
import json
import time

state = None
while True:
    try:
        conn = http.client.HTTPConnection("blob", 9000, timeout=0.5)
        conn.request("GET", "/_blob/ready")
        ok = conn.getresponse().status == 200
        conn.close()
    except OSError:
        ok = False
    if ok != state:
        print(json.dumps({"t": time.time(), "ready": ok}), flush=True)
        state = ok
    time.sleep(0.01)
