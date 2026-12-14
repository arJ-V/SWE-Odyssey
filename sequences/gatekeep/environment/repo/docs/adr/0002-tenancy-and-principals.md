# ADR 0002: Tenancy and principals

Status: accepted (2023-04, amended 2024-11 and 2025-11)

## Credentials and principals

| Credential | Presented as | Principal kind | Policy label | Identity (`X-GK-Principal`) |
|---|---|---|---|---|
| Root token `gk1.<claims>.<sig>` | `Authorization: Bearer` | `token` | `<tenant>/<jti>` | `token:<jti>` |
| API key `gkk_...` | `Authorization: Bearer` | `key` | `<tenant>/<name>` | `key:<tenant>/<name>` |
| Legacy Basic login | `Authorization: Basic` | `basic` | `<tenant>/<login>` | `basic:<login>` |

Root tokens are HMAC-SHA256 signed with the tenant's active key (`gk.token_keys`) over `gk1.` and
the claims' base64url text (see Keys). Claims: `jti`, `ten` (tenant), `sub`, `scp` (scopes), `exp` (Unix
seconds, business time), optionally `pfx` (a path prefix the token is limited to) and `par` (see
children). `gatectl token mint` issues them.

A credential's scopes are fixed when it is issued: changing a plan changes what credentials issued
afterwards get, not those already out.

Routes say which kinds they take (`auth` in `gateway/routes.toml`).

The auth slot turns a presented credential into a principal through the authenticators
(`gk_auth::AUTHENTICATORS`): each takes one kind of credential and produces one principal kind.
`Principal::KINDS` lists exactly the kinds they produce, no more (`gatectl verify`, H3-kinds), so
that a policy rule can only name a kind some credential really produces.

## Keys

A tenant has one active key, which signs every root token issued now. Rotation (`gatectl
credentials rotate-key`) makes a new key active; the key it replaces stops signing but keeps
verifying the tokens it signed until it is retired, so rotating never cuts off an issued token. A
retired key verifies nothing. The token itself does not name its key: the gateway tries the
tenant's keys that still verify, the active one first.

## Children

`POST /v1/tokens/child`, with a token as bearer and a body `{"scopes", "expires_in_s",
"path_prefix", "label"}`, mints a token for a narrower use: a partner hands it to a subcontractor
or a batch job. The child is a root-format token signed with the tenant's key, with `par` naming
its parent, and is recorded in `gk.token_children`.

## Tenancy

- A credential fixes its tenant. The tenant slot alone makes `TenantCtx` (that tenant and its
  plan).
- The tenant a request is about, the **resource tenant**, comes from its route: the `{tenant}`
  segment for `tenant_from = "path"`, the credential's own tenant for `tenant_from = "principal"`.
- Whether a credential may reach another tenant's data is decided by policy (ADR 0003): the tenant
  layer holds isolation. The tenant slot makes no such decision.
- A route whose upstream reads the tenant from a query parameter names it (`tenant_param`); the
  tenant slot overwrites that parameter with the credential's tenant, so the upstream never sees a
  tenant the caller chose.

Why: one rule for where a tenant comes from, and one place that decides isolation.
