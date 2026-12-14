# Postmortems

One file per incident, named `YYYY-MM-<what happened>.md`, written by the incident's lead within a
week of closing it (docs/runbooks/incident-response.md). They are blameless: they name decisions,
systems and missing checks, not people. Customers are named by what they are ("a newsroom customer"),
never by tenant id; an incident record that needs the id keeps it, not the postmortem.

## Format

```
# <date>: <what customers saw, in one line>

Severity, duration, where (production, staging).

## What happened        what customers or the team saw, in order, with times (UTC)
## Why                  the causes; usually more than one
## What we changed      each change, with the file or ADR it lives in now
## Still open           what was decided and not done yet, and who owns it
```

## Index

| File | Where | In one line |
|---|---|---|
| [2025-03-half-published-api-stage.md](2025-03-half-published-api-stage.md) | production | Two overlapping deploys published an UploadAPI stage without two of its routes |
| [2025-05-probe-crash-loop.md](2025-05-probe-crash-loop.md) | production | A narrowed role made every probe run fail; uploads waited in the dead-letter queue |
| [2025-08-render-throttling.md](2025-08-render-throttling.md) | production | A customer's bulk import was throttled by Lambda and rendering failed instead of waiting |
| [2025-11-export-filled-disk.md](2025-11-export-filled-disk.md) | operator workstation | A hand-run export filled its disk and a truncated copy went to a customer |
| [2026-01-kms-key-disabled-staging.md](2026-01-kms-key-disabled-staging.md) | staging | A key clean-up disabled the content key; nothing could be read or written for a day |
| [2026-02-webhook-retry-storm.md](2026-02-webhook-retry-storm.md) | staging (pilot) | Webhook retries in lockstep knocked a pilot customer's receiver over twice |
