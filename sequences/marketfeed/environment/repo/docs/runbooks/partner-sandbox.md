# Runbook: the partner sandbox

Partners will receive data from us at HTTPS endpoints they operate. This account has no route to
them, so `mf-partner-sandbox` stands in for every partner endpoint.

A delivery is an invocation of the function with

```json
{"partner_id": "<partner>", "event": { ... }}
```

and the answer is what the endpoint would have said: `{"status": 200, "received": "<id>"}` when
the delivery was accepted, `{"status": 503, ...}` while the partner is down, `{"status": 400}`
for a delivery that is not of that shape. Only accepted deliveries are recorded, in arrival
order, in the `sandbox_deliveries` table (key `partner_id`, sort key `received`; `event` is the
delivered event as JSON text).

```sh
python3 tools/partner_sandbox.py down harborline         # the endpoint answers 503
python3 tools/partner_sandbox.py up harborline
python3 tools/partner_sandbox.py deliveries harborline --last 10
```

The switches are `sandbox:<partner>` items in the `settings` table. The sandbox can be invoked
only by the service's functions, and its table is written only by the sandbox: what is recorded
there was delivered by the system. Nothing delivers to it yet.
