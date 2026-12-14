# ADR 0014: Issuance and key rotation

Status: accepted (2026-02)

## Context

Root tokens were issued by operators only (`gatectl token mint`, the console). An integration
asked support for a token, was given one that lived a year, kept it in its configuration and asked
again when it expired or was exposed. Long lives had two costs. A rotated-out key had to keep
verifying for as long as the longest token it had signed (ADR 0002, "Keys"), so a rotation done
because a key might be known to someone else did not end that key's tokens for months. And a
partner that held only an API key could not delegate: children are made from root tokens (ADR 0002,
"Children"), and an API key is not one.

Partners asked for the standard machine-to-machine grant: present your own credential, get a
short-lived token, ask again when it runs out.

## Decision

**The token endpoint.** The gateway answers OAuth 2.0's client-credentials grant (RFC 6749,
section 4.4) on a route of its own, `POST /oauth/token` (`crates/gk-gateway/src/router.rs`,
`local_routes`; the handler is `crates/gk-gateway/src/oauth.rs`). The decision is
`gk_auth::issuer` (`crates/gk-auth/src/issuer.rs` and `issuer/`), which reads nothing itself and is
tested without a database.

| | |
|---|---|
| Client | an API key, presented as `Authorization: Bearer gkk_...`; no other credential |
| Body | `application/x-www-form-urlencoded` (or a JSON object of strings): `grant_type=client_credentials`, optional `scope`, `expires_in`, `client_id` |
| Answer | `{"access_token", "token_type": "Bearer", "expires_in", "scope"}`, `Cache-Control: no-store` |
| Route | tier `admin`, auth `key`: the admin window limits issuing per key (ADR 0005); local routes are not governed by policy (ADR 0003) and write no access record (ADR 0010) |

The client authenticates through the auth slot like on any route that takes keys. A key is the
client because it is already a tenant's long-lived machine credential, revocable and listed in the
console; a second kind of client secret would be a second thing to issue, rotate and revoke. A root
token is never a client: a token that may fetch a fresh token renews itself for ever. A child is a
narrowing of its root and never becomes a root. A legacy Basic login never becomes a bearer token,
`basic_fallback` or not.

**What is issued.** A root token (ADR 0002) of the key's tenant:

- `scp`: the scopes on the key that the tenant's plan grants and the scope catalog lists, read at
  the moment of issue. With no `scope` parameter, all of them; with one, exactly the scopes named,
  each of which must be issuable, or nothing is issued. A request is refused rather than quietly
  narrowed, so no client holds a token it believes carries a scope it does not.
- `sub`: `client:<key name>`. The tenant is the token's own, so the two name the key.
- `exp`: an hour after issue, or sooner if `expires_in` asks (300 to 3600 seconds), business time
  (ADR 0007). There is no refresh token (RFC 6749, 4.4.3): the client asks again.
- no `pfx`, no `par`.

The scopes are frozen at issue, which is ADR 0002's rule for every credential: a later change to the
plan or the key reaches tokens issued afterwards, never tokens already out. The issuer therefore
reads the key's row and the plan's scopes from the database in the issuing transaction, not from the
snapshot. That transaction also takes the key's row `FOR SHARE`, so a revocation of the key either
lands first and refuses the issue, or waits for it. The new token is recorded in `gk.tokens` in the
same transaction, before the answer is sent, so every issued token can be listed and revoked like
any other.

**Keys.** A token is signed with its tenant's active key. A tenant's keys are active,
verify-only or retired (`crates/gk-auth/src/issuer/keyring.rs`):

| State | Signs | Verifies | Becomes it by |
|---|---|---|---|
| active | yes | yes | `gatectl credentials rotate-key` (the new key) |
| verify-only | no | yes | the same rotation (the key it replaced) |
| retired | no | no | `gatectl credentials retire-key` (verify-only keys only) |

The issuer signs with the database's active key only once the gateway's snapshot verifies with it.
Between a rotation's commit and the notification that rebuilds the snapshot, an issue is refused
(`internal`, "has not loaded ... yet; retry"): a token signed with a key the gateway does not yet
hold would be refused by the gateway that issued it. It never falls back to the previous key, which
stopped signing when it was rotated out. Kids are never reused and a retired key does not come back.

A token does not name its key, and nothing derived from a root token may depend on which key is
active: a root under a verify-only key verifies, and its children (ADR 0002) are accepted while it
is (`crates/gk-gateway/tests/oauth_live.rs` pins this through the child endpoint).

**Errors.** The house's (ADR 0006), rendered by the trace slot, not RFC 6749's
`{"error": "invalid_scope"}` (section 5.2): one error shape for everything the gateway answers.

| Code | When |
|---|---|
| `bad_request` (400, detail shown) | not `client_credentials`; a malformed or unissuable `scope`; `expires_in` out of range; `client_secret` in the body; a `client_id` that is not the presented key; a parameter sent twice; a body that is not a form or JSON |
| `token_required` (401) | no credential |
| `credential_not_accepted` (401) | a credential that is not an API key |
| `key_invalid` (401) | the key is unknown, or revoked in the database although the snapshot still holds it |
| `tenant_unknown` (403) | the key's tenant is gone |
| `internal` (500) | the database failed, the tenant has no active key, or the gateway has not loaded it yet |

## Consequences

- An issued token is an ordinary root token everywhere after issue: policy names it as
  `token:<tenant>/*`, the auth slot verifies it from the snapshot, its calls are billed to its
  tenant (ADR 0012). Nothing on the proxy path reads the database because of it.
- Limits keyed by `principal` see each issued token as its own credential, so a client that asks
  for a new token every few minutes starts each with a fresh allowance. A limit that must hold a
  client or a tenant as a whole is keyed by tenant (ADR 0005); the token endpoint itself is held by
  the admin window, per key.
- Revoking a key stops its issues at once (the issuing transaction reads the row), but tokens
  already issued live out their hour. When a key is exposed, revoke its tokens too: they are the
  tenant's `gk.tokens` rows with `sub = client:<name>` (`gatectl credentials list --sub client:`).
- A plan change reaches issued tokens within the hour, as they are renewed. Operator-minted tokens
  keep their scopes until they expire (the console says how many).
- Tokens from the endpoint never keep a rotated-out key in use for more than an hour. Operator-minted
  tokens still can, for their whole life; runbook `key-rotation.md` says when a verify-only key may
  be retired.
- A partner moving a bot off a Basic login is given an API key; the bot uses the key or exchanges it
  here for tokens it can delegate from.
- The endpoint answers form bodies as the RFC asks and JSON for clients that cannot send a form.
  Unknown parameters are ignored (RFC 6749, 3.2), so a client library that sends `audience` or
  `resource` still works.
- `cargo test -p gk-auth` covers the issuer and key rotation against snapshots;
  `cargo test -p gatekeep -- --ignored` runs the endpoint against a workstation's gateway and
  database (runbook `release.md`).
