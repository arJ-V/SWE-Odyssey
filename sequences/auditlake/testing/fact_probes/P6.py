"""P6: a Lambda response is limited to about 6 MB (and API responses are no larger).

Fallback when the emulator does not enforce it: al-query enforces a 1 MB page cap itself.
"""
import json

from _probe import client, done, function, suffix

fn = f"probe-p6-{suffix()}"
function(fn, 'def handle(event, context):\n    return {"statusCode": 200, "body": "x" * int(event["n"])}\n', timeout=60)
lam = client("lambda")
out = {}
for n in (1_000_000, 5_000_000, 7_000_000):
    r = lam.invoke(FunctionName=fn, Payload=json.dumps({"n": n}).encode())
    body = r["Payload"].read()
    out[n] = (r.get("FunctionError"), len(body), body[:160].decode(errors="replace") if r.get("FunctionError") else "")
    print(n, out[n])
done(out[5_000_000][0] is None and out[7_000_000][0] is not None,
     "a 5 MB response is returned and a 7 MB response fails" if out[7_000_000][0] else
     "a 7 MB response is returned whole: the emulator does not enforce the limit")
