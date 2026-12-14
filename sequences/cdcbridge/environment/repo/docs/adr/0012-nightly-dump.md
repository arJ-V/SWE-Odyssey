# ADR 0012: The nightly catalogue dump

Status: accepted (2024-02)

## Context

The catalogue team needs the storefront's catalogue as customers see it each day, and the
product master. When the bridge started, the catalogue's logic lived in the storefront and its
inputs were not all replicated.

## Decision

A nightly job (`cdcctl dump run`, 02:00 UTC in `deploy/schedules.yaml`) copies the storefront's
catalogue for the business day into `dump.catalogue_daily` (one day per run, kept) and
`raw.catalogue` (the latest day), and the product master into `raw.products`. It is the only code
outside `modules/apply` that writes `raw` (gate allowlist). Marts `catalogue_current` and
`price_history` and the `catalogue-feed` export read its copies.

## Consequences

The catalogue is as fresh as the last dump. Retire the dump when the stream carries what it copies.
