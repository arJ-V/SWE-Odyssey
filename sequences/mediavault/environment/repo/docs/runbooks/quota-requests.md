# Quota requests

A tenant's `quota_bytes` is the storage it has bought. Requests to change it come from the customer
through account management, or from sales with a new order. This page is who decides what, and the
rules for making the change; the command is in docs/runbooks/console.md ("Plans and quotas").

## Who decides

- **Sales and account management** decide the quota: what was bought, a trial allowance, an add-on.
  Engineering does not grant quota, and on call does not raise one to clear a customer's error.
- **Engineering** answers questions about usage: what the tenant's figure is made of, why it moved.
  docs/runbooks/billing.md ("A tenant's figure changed more than its uploads explain") is where to
  start; the figure the console compares a quota with is the tenant record's `used_bytes`, and the
  basis it was computed on is the one the portal shows beside it (`GET /usage`, docs/portal-api.md).

## Rules

- **One change, one reason.** `bin/mvctl tenants set-quota <tenant> --quota <size> --reason "..."`.
  The reason names the order or the request ("2 TiB add-on, order 88213"), so the history
  (`bin/mvctl tenants history <tenant> --attribute quota_bytes`) explains itself.
- **Exact sizes.** Quotas are written in bytes or binary units (`512GiB`, `2TiB`) and stored exactly
  as typed. Do not convert to decimal units on the way, and do not round to something that looks
  nicer.
- **A quota change touches the quota only.** It never writes `used_bytes`, and nothing about a quota
  request is a reason to change how usage is counted (ADR 0015).
- **Not below usage without saying so.** A quota below the tenant's current figure is refused
  (`409 quota_below_usage`). `--allow-below-usage` is for a downgrade the customer asked for and was
  told the consequence of; say so in the reason.
- **Plan changes and quotas are separate.** `set-plan` keeps the quota unless `--plan-quota` asks for
  the new plan's default. A customer moving plan with a negotiated quota keeps it.
- **Changes from an outdated view are refused** (`409 stale`): read the tenant again and decide again,
  rather than retrying the same command.

## What the customer sees

The portal's usage page (`GET /usage`) shows the quota and the figure next to it as soon as the
change is written; the console's history shows who changed it and why. Account management tells the
customer; we do not.
