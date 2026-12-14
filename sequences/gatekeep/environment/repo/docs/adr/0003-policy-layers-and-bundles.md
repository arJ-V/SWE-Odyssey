# ADR 0003: Policy layers, bundles and the two checks

Status: accepted (2023-09, amended 2025-02)

## Bundles

Policy lives in bundles, `policies/<layer>/<name>.v<N>.toml`, in three layers:

| Layer | Holds | Examples |
|---|---|---|
| `platform` | What the platform itself needs across tenants | support console, warehouse sync |
| `tenant` | Isolation between tenants, tenant-wide exceptions | tenant-isolation, partners |
| `route` | What each route allows; a route bundle lists the routes it governs (`routes`) | orders, files, bulk |

A rule has `id`, `effect` (`allow` or `deny`), `principals` (`token:*`, `key:*`, `basic:*`,
`token:<tenant>/*`, `key:<tenant>/<name>`), `scopes` (all required), `tenants` (`*`, `$own`,
`$other` or tenant ids, matched against the request's resource tenant, ADR 0002), `actions` (HTTP
methods or `*`) and `resources` (canonical path patterns: `*` one segment, `**` the rest). Route
bundles allow with `tenants = ["*"]`: isolation is the tenant layer's job, not every route's.

## Evaluation

A write route's `scope` is checked first (`scope_missing`). Then the layers run in order: platform,
tenant, route.

- Inside a layer, a matching deny beats a matching allow.
- **The first layer that reaches a decision ends evaluation.** A layer where no rule matches passes
  the request on.
- No decision anywhere is a deny (`policy_denied`).

So a platform allow is final (the support console reads across tenants without the tenant layer
ever seeing the request), and the tenant layer decides only what the platform layer left open.

## Versions

A deployed version never changes: `policies/bundles.lock` holds each version's sha256
(`gatectl policy lock` adds new ones; `gatectl verify` fails a changed one, `H3-bundle-lock`). A
change is a new version with `supersedes = <previous>`; it keeps every rule id of the version it
supersedes, or names the rules it drops in `retires`. `gatectl deploy` activates the newest
version of each bundle.

## The two checks

1. `gatectl check-policy` lints each file on its own: fields, effects, pattern syntax, versions,
   the lock. It runs in `gatectl verify` and before every deploy of the policies component.
2. The gateway compiles every active bundle against the running system, at every snapshot rebuild:
   principal kinds the auth slot produces (`Principal::KINDS`), scopes in the scope catalog,
   resources that reach a route the bundle governs, and supersession against the version it
   supersedes (which must have been deployed). The gateway's log names the bundle, the rule and the
   reason when it cannot compile one; `GET /admin/snapshot` lists the bundles and versions of the
   snapshot in force.

The linter cannot know the system; only the gateway can. A bundle can pass the first check and
fail the second.

Why first-applicable across layers and deny-overrides inside them: the platform's own needs must
not depend on every tenant rule anticipating them, and inside one layer a deny is always the
careful reading.
