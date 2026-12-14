# Verifying signatures

Every request carries `X-Relay-Signature: t=<unix seconds>,v1=<hex>[,v1=<hex>...]`. Verify it before
you trust the body. The specification is [docs/signing.md](../signing.md); the SDKs implement it and
all three pass the same test vectors.

## Go

```go
import "relaybox.invalid/relay/sdk/go/relaysig"

body, _ := io.ReadAll(io.LimitReader(r.Body, 1<<20))
if err := relaysig.Verify(r.Header, body, []string{secret}, time.Now()); err != nil {
    http.Error(w, err.Error(), http.StatusUnauthorized)
    return
}
```

## Python

```python
from relaysig import Verifier, SignatureError

verifier = Verifier([os.environ["RELAY_WEBHOOK_SECRET"]])
try:
    verifier.verify(request.headers.items(), request.get_data())
except SignatureError as e:
    abort(401, str(e))
```

For any WSGI app: `app = relaysig.wsgi.VerifyingMiddleware(app, secrets=[...])`.

## TypeScript (Node 22.6+)

```ts
import { verifyRequest } from "@relaybox/relaysig/node";

const body = await verifyRequest(req, [process.env.RELAY_WEBHOOK_SECRET!]);
```

## The rules

1. Take `t` and every `v1` value from `X-Relay-Signature`.
2. Refuse the request when `t` is more than 300 s from your clock. Keep your clock synchronised.
3. Build the canonical string from `X-Relay-Delivery`, `t`, the headers listed in
   `X-Relay-Signed-Headers` (if any) and the body **as received**, before any parsing:

   ```
   v1\n<delivery id>\n<t>\n<signed header lines>\n\n<hex sha256 of the body>
   ```

4. Accept when any `v1` equals the hex HMAC-SHA256 of that string under any secret you hold.

A request may carry several `v1` values; keep a list of secrets in your receiver ([secrets.md](secrets.md)).

## Common mistakes

- **Verifying a re-serialised body.** A framework that parses JSON and you then `json.dumps` it
  changes the bytes (spacing, key order, escapes). Verify the raw body.
- **A proxy that rewrites headers.** Headers listed in `X-Relay-Signed-Headers` are signed; a proxy
  that changes them breaks verification.
- **Comparing with `==`.** Use a constant-time comparison (the SDKs do).
- **A clock that drifts.** Five minutes of drift and every request fails with "timestamp outside the
  tolerance".

## Checking a request by hand

`python -m relaysig --secret whsec_... --headers headers.txt --body body.json` verifies a request your
receiver logged.
