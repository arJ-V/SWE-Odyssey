# ADR 0012: Metering

Status: accepted (2026-02)

## Context

Finance invoiced usage from counts support pulled out of the gateway's logs: per machine, rotated,
and with no record of which answers were refusals. Tenants disputed invoices that counted requests
the gateway had turned away, and nobody could say how a number had been made.

## Decision

`gk-meter` (`crates/gk-meter`) counts billable usage from the access records (ADR 0010) and
nothing else. It reads `audit.access`, `gk.tenants` and the `billing.*` tenant settings; it writes
no table. The rule is one function (`crates/gk-meter/src/rule.rs`, `classify`):

1. **A request the gateway refused is never billed.** A record with an error `code` (ADR 0006) is
   excluded, whatever the code and whatever the status. The meter keeps no list of codes, so a
   refusal the gateway learns later is excluded the day it ships, as long as its record carries
   its code.
2. A record without a route or a tier is not usage.
3. **The tier on the record prices the request.** The rate card
   (`crates/gk-meter/rates.toml`) says per tier whether a served request is billed and how many
   units it is. The meter never reads the path: the tier is the route the gateway matched (ADR
   0004), which is what the tenant's plan names. A tier the card does not name is unrated.
4. An upstream's own failure (5xx without a code) is not billed; its other answers are (an order
   that does not exist was still looked up).
5. **The caller pays**: usage belongs to `actor_tenant`, the tenant of the credential that made
   the call (ADR 0002), never to the tenant whose data was read. Tenants of the `internal` plan and
   callers that are not (or no longer) tenants are not billed.

Days are UTC calendar days of business time (ADR 0007). `gk-meter export` writes one finance file
per run (`usage-<day>.csv`: day, tenant, plan, currency, tier, requests, units each, units) and an
exclusions file beside it (day, caller, reason, records). It exports only days that are over and
still wholly inside the access history (14 days), and refuses to write a file with unrated usage
in it. Every record of a day is either billed or excluded once; the meter checks that before it
prints or writes.

## Consequences

- The access record is an invoice line. A refusal written without its `code`, or with the status
  of a served request, is billed to the tenant. A record's `tier` and `actor_tenant` decide price
  and payer; changing what they mean is a change to invoices (ADR 0010).
- Moving a route to another tier changes its price from the next day on. A new tier needs a rate
  card entry before its first export (runbook `metering.md`).
- The meter is not a release crate and is not deployed with the gateway. It reads the tables the
  gateway's migrations make, so it is built from the same commit as the gateway it meters.
