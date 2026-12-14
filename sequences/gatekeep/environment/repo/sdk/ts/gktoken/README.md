# @gatekeep/gktoken (TypeScript)

Inspect gatekeep tokens and mint narrower children of them. Node 20 or a browser; no dependencies
(the sources use `fetch`, `TextDecoder` and `AbortController` only, so they compile without
`@types/node`). The API, the caveat's fields and the errors are the Python SDK's
(`../../python/gktoken`); see `../../README.md` for both.

```ts
import { Client, attenuate, inspect, expired } from "@gatekeep/gktoken";

const info = inspect(token);                  // kind, tenant, jti, sub, scopes, exp, prefix, parent
expired(info);                                // by this machine's clock; the gateway uses its own

const child = await attenuate(token, { scopes: ["orders:read"], label: "nightly-report" });
const client = new Client("https://api.gatekeep.example", { timeoutMs: 5000 });
const narrower = await client.attenuate(child, { prefix: "/t/t-acme/orders/2026", expires_in: 600 });
```

Errors are `GkTokenError` with a `code`: `token_invalid`, `caveat_invalid`, the gateway's own code
for a refusal (`GatewayError` also has `status` and `correlationId`), `gateway_unreachable` or
`bad_response`. `checkVectors` checks the SDK against the shared vectors, given the three files'
contents.

## Build and test

```
tsc -p tsconfig.json                                   # dist/
tsc -p tsconfig.test.json && node build/test/run.js    # the suite (GKTOKEN_TEST=<name> runs some)
```

The live tests against a running gateway are the Python suite's (`tests/test_live.py`).
