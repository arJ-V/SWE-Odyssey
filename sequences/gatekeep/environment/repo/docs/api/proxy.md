# The proxy listener: API reference

What a client of the gateway can rely on. The proxy listener is `127.0.0.1:8080` on a workstation
(`GK_PROXY_ADDR`); tenants reach it through the platform's public address. Everything here is
decided by files in this repository, named beside each section; when this page and a file differ,
the file is right and this page is fixed.

## Credentials

Every route except the public ones takes a credential in `Authorization` (ADR 0002):

| Credential | Header | Taken by |
|---|---|---|
| Root token `gk1.<claims>.<sig>` | `Bearer <token>` | routes with `token` in `auth` |
| API key `gkk_...` | `Bearer <key>` | routes with `key` in `auth`, and `POST /oauth/token` |
| Legacy Basic login | `Basic <base64(login:password)>` | the `/legacy/...` routes; elsewhere only while `basic_fallback` is on (`gateway/routes.toml`) |

A credential carries its tenant and its scopes, fixed when it was issued. A request with no
credential is 401 `token_required`; a credential of a kind the route does not take is 401
`credential_not_accepted`. Credentials never reach the services: the gateway removes
`Authorization` and tells the service who called in its own headers (ADR 0008).

## Routes

Routes are `gateway/routes.toml`; `bin/gatectl audit-routes` prints them with their limits and
policy. A request takes the route whose prefix matches the most path segments among those that
allow its method; `{tenant}` is the tenant whose data the request is about.

| Prefix | Service | Reads | Writes (scope) | Tier |
|---|---|---|---|---|
| `/t/{tenant}/orders` | orders-svc | `GET` | `POST PUT PATCH DELETE` (`orders:write`) | standard |
| `/t/{tenant}/orders/bulk` | orders-svc | `GET` | | bulk |
| `/t/{tenant}/catalog` | orders-svc | `GET` | `POST PUT` (`orders:write`) | standard |
| `/t/{tenant}/shipments` | orders-svc | `GET` | `POST PUT` (`orders:write`) | standard |
| `/t/{tenant}/invoices` | ledger-svc | `GET` | `POST PUT` (`invoices:write`) | standard |
| `/t/{tenant}/invoices/export` | ledger-svc | `GET` | | bulk |
| `/t/{tenant}/ledger` | ledger-svc | `GET` | | standard |
| `/t/{tenant}/payments` | ledger-svc | `GET` | `POST` (`invoices:write`) | standard |
| `/t/{tenant}/reports` | reports-svc | `GET` | | standard |
| `/t/{tenant}/files` | files-svc | `GET` | `POST PUT DELETE` (`files:write`) | standard |
| `/t/{tenant}/files/bulk` | files-svc | `GET` | | bulk |
| `/t/{tenant}/admin` | admin-svc | `GET` | `POST PUT DELETE` (`admin:manage`) | admin |
| `/t/{tenant}/webhooks` | sync-svc | `GET` | `POST DELETE` (`admin:manage`) | standard |
| `/legacy/reports`, `/legacy/export` | reports-svc | `GET`, Basic only | | legacy |
| `/ping`, `/status` | admin-svc | `GET`, no credential | | public |

- A write needs its route's scope on the credential (403 `scope_missing`). Whether a read is
  allowed, and whether a credential may reach another tenant's data at all, is decided by the
  policy layers (ADR 0003); a refusal there is 403 `policy_denied`.
- A path is handled in its canonical form (ADR 0004): the gateway decides on, and the service
  receives, the same path. A path that cannot be made canonical is refused before it is routed.
  Report names that contain `/` are sent encoded (`Q3%2F2026`) on the legacy routes.
- No route matches: 404 `route_not_found`; a route matches but not the method: 405
  `method_not_allowed`.

## The gateway's own routes

Answered by the gateway itself (`crates/gk-gateway/src/router.rs`, `LOCAL`). They pass the same
slots as proxied routes, but no policy bundle governs them and they write no access record.

| Route | Credential | Body | Answer |
|---|---|---|---|
| `GET /healthz` | none | | `ok` |
| `POST /v1/tokens/child` | a root token | `{"scopes", "expires_in_s", "path_prefix", "label"}` | `{"token": "..."}`, a narrower token for a part of your system (ADR 0002) |
| `POST /oauth/token` | an API key | `grant_type=client_credentials`, optional `scope`, `expires_in` (form or JSON) | `{"access_token", "token_type", "expires_in", "scope"}`, `Cache-Control: no-store` (ADR 0014) |

A child or an issued token is for reuse until it expires. Asking for one per request is refused by
no rule, but it costs the gateway a database write each time
(`docs/postmortems/2025-03-18-database-connections-exhausted.md`).

## Headers

- Every response carries `X-GK-Correlation`, the request's id, made by the gateway. Quote it in
  any report: support finds the request by it.
- `X-GK-*` headers a client sends are removed before the service sees the request; a client
  cannot speak for the gateway.
- From the service's response, only the headers in `gateway/headers.toml` pass:
  `content-type`, `content-length`, `content-disposition`, `cache-control`, `etag`,
  `last-modified`, `location`, `retry-after`.

## Errors

An error the gateway produces has one shape (ADR 0006), whatever slot refused:

```
{"error": {"code": "scope_missing", "message": "The credential lacks the scope this route needs.", "correlation_id": "..."}}
```

`code` is stable and is what a client branches on; `message` is for people and may change. Every
code, its status and whether it sends `Retry-After` or `WWW-Authenticate` is in
`errors/taxonomy.toml`. An answer without this shape came from the service behind the route, with
the service's own status and body (ADR 0017).

## Retrying

The gateway never retries a request (ADR 0017). Clients should:

- on 429, wait the `Retry-After` seconds before the next request on that credential, and not
  retry sooner;
- on 502 `upstream_unavailable`, retry reads with exponential back-off and jitter, starting at a
  second; there is no `Retry-After`, because nobody knows when the service will be back;
- never retry a write that may have reached the service (a 502 after a timeout, a broken
  connection) without the service's own idempotency mechanism: the first attempt may have
  succeeded;
- on 401 and 403, not retry at all: the answer will not change until the credential does.
