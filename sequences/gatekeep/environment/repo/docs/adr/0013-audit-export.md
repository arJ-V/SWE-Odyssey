# ADR 0013: Audit export

Status: accepted (2026-02)

## Context

Tenants' security teams want the audit trail (ADR 0005) in their own SIEM, next to everything else
they alert on. admin-svc's audit view is a page they have to go and read.

## Decision

`gk-audit-export` (`crates/gk-audit-export`) ships `audit.events` entries to destinations the
platform team configures per tenant (runbook `audit-export.md`).

- **What ships**: an entry's `id`, `kind`, `tenant`, `at`, `correlation_id`, `detail` and
  `fields`. Never `internal`: the export's query does not select it and its entry type has no
  place for it (`crates/gk-audit-export/src/entry.rs`, `source.rs`). This is ADR 0005's rule that
  `internal` never leaves the platform, made structural.
- **To whom**: an entry goes only to its own tenant's destinations. Entries without a tenant
  (plan changes, platform events) are never exported.
- **Delivery**: at least once, in id order per destination, in batches. A destination's cursor
  (the last id its sink accepted) is a file in the export's state directory; receivers deduplicate
  on `id`. One failing destination waits (backing off up to five minutes) without holding up the
  others.
- **Commit order**: ids are assigned at insert and become visible at commit, so the export ships
  only up to a watermark below which every id is either visible or has been missing for 30 seconds
  (a rolled-back insert). An entry is never skipped because a later one committed first.
- **Where**: HTTP destinations are URLs on the SIEM relay, on the platform's private network,
  which holds tenants' SIEM endpoints and credentials and converts to their formats. The export
  posts JSON batches and never speaks to the internet. A file destination appends JSON Lines (a
  workstation, or a spool a forwarder tails).

## Consequences

- Whatever a writer puts in `detail` or `fields` reaches tenants' SIEMs within seconds and cannot
  be recalled. Keys, upstream addresses, operator names and other internals go in `internal`
  (ADR 0005), whatever kind of entry is written.
- `fields` is a contract with tenants' alert rules: a renamed or removed key breaks their alerts
  silently. Add keys; do not repurpose them.
- The export is not a release crate and is not deployed with the gateway.
