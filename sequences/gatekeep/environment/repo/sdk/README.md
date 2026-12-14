# Partner SDKs

Two SDKs with one API, for partners' integrations (ADR 0015):

| | Where | Runtime | Dependencies |
|---|---|---|---|
| Python | `python/gktoken/` (package `gktoken`) | Python 3.9+ | none |
| TypeScript | `ts/gktoken/` (`@gatekeep/gktoken`) | Node 20, browsers | none |

Both do two things:

- `inspect(token)`: what a token claims (tenant, id, subject, scopes, expiry, prefix, parent), read
  without the tenant's key. It cannot tell whether the gateway will accept the token.
- `attenuate(token, caveat)`: a child of `token` for a narrower use (ADR 0002, "Children"), from the
  gateway's child endpoint, `POST /v1/tokens/child`. A caveat has any of `scopes`, `expires_in`
  (seconds), `prefix` (a canonical path) and `label` (who the child is for, 1-64 printable
  characters). What it leaves out the child keeps from the parent.

```python
import gktoken
child = gktoken.attenuate(token, {"scopes": ["orders:read"], "prefix": "/t/t-acme/orders",
                                  "expires_in": 3600, "label": "nightly-report"})
```

```ts
import { attenuate } from "@gatekeep/gktoken";
const child = await attenuate(token, { scopes: ["orders:read"], label: "nightly-report" });
```

The gateway is `GK_GATEWAY` (default `http://127.0.0.1:8080`, a workstation's `bin/gatectl up`), or
pass a `Client`. A partner with only an API key gets a root token to attenuate from `POST
/oauth/token` (ADR 0014).

## Vectors

`vectors/` pins the token format and what the SDKs do with it, for every language that handles our
tokens: the Python and TypeScript SDKs and the gateway (`crates/gk-auth/tests/sdk_vectors.rs`).

| File | Holds |
|---|---|
| `roots.json` | root-format tokens signed with the vectors' own key (`key_hex`, never a tenant's): claims, token, signature, inspection, and the gateway's verdict |
| `malformed.json` | strings that are not usable tokens: what `inspect` raises, what the gateway answers |
| `children.json` | caveats on a token of `roots.json`, with the request the SDK sends, or the error it raises before sending anything |

Each file's `description` states the rules. A change to the format or to the SDKs' behaviour starts
with the vectors; all three languages must pass before it ships.

## Tests

```
sdk/test.sh            # both SDKs' suites (each checks the vectors) and the Rust side (cargo)
sdk/test.sh sdks       # the SDKs only
```

`cargo test --workspace` runs the Rust side of the vectors; `cargo test -p gk-auth --test
sdk_vectors -- --ignored` also runs both SDKs' suites. Nothing reaches the network: the clients are
tested against fakes. The live tests mint a child from a running gateway and use it:

```
TOKEN=$(bin/gatectl token mint --tenant t-devco --scopes orders:read,invoices:read --ttl 600)
GK_LIVE_GATEWAY=http://127.0.0.1:8080 GK_LIVE_TOKEN=$TOKEN GK_LIVE_TENANT=t-devco sdk/test.sh sdks
```
