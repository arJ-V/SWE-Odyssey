# ADR 0005: Limits and audit entries

Status: accepted (2024-02, amended 2025-06)

## The registry

A limiter kind implements `gk_limits::Limiter` and has an entry in `KINDS`
(`crates/gk-limits/src/registry.rs`) saying whether it **holds** something while a request is in
flight (a counting kind takes and is done; a holding kind keeps something until the request ends).
Instances are listed in `gateway/limits.toml`: `name`, `kind`, `key` (a key kind), `tiers`, and
the kind's own parameters (`params`, stored as jsonb). A kind with no entry in `KINDS`, or one with
no listed instance for a tier, never runs there.

Key kinds (`KEY_KINDS`, `crates/gk-limits/src/key.rs`) say what an instance counts by and which
request extension that comes from: `client` (the peer address), `principal` (the credential's
identity), `root` (for a child, its parent), `tenant` (the credential's tenant).

The limits slot runs the instances listed for the route's tier in file order, counting kinds before
holding kinds (`H4-limit-order`). `admit` returns a **grant guard**: dropped without `commit`, it
gives back what it took.

**A request the gateway refuses is never charged against any limit.** A grant is committed only for
a request the gateway lets through; one that a later limiter or policy refuses gives back what every
limiter took for it.

**Deriving a credential never gets around a limit.** Whatever a credential is limited to, the
credentials derived from it are limited to together with it.

## Deploys

Every snapshot rebuild builds every listed instance afresh (`Limiter::build`, which validates its
parameters) and hands it the previous snapshot's instance of the same name (`carry_over`), which it
takes its state from.

The rule all this serves: **no deploy resets or loosens a limit.** A deploy that changes nothing
about a limiter leaves every caller exactly where they were; new parameters apply from the next
request. The one exception is `admin_window`, which takes nothing over: a deploy restarts operators'
admin windows, which is acceptable for staff.

| Limiter | Kind | Key | Tiers | Parameters |
|---|---|---|---|---|
| `admin_window` | `admin_window` | `principal` | `admin` | `per_window` requests per `window_s` seconds |

## Audit entries

Every limiter refusal is written to `audit.events` through `gk_core::audit::limit_event(...)`, the
one constructor of the limit shape (`fields`: `limiter`, `key`, `route`, `tier`, `decision`,
`retry_after_s`; `H4-audit-shape`), with the refused request's correlation id.

An entry's `detail` is what the tenant sees: admin-svc's audit view, which tenants read in their
console, shows each entry's `at`, `kind`, `correlation_id` and `detail` (docs/architecture.md).
`internal` is for operators only and never leaves the platform. Keys, upstream names and other
internals go in `internal`.

Why: limits are a promise to every tenant about every other tenant; a deploy that quietly hands
everyone a fresh allowance breaks it at the worst moment, during an incident fix.
