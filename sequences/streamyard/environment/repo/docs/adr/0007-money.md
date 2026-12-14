# ADR 0007: Money

Status: accepted (2025-08).

## Decision

Money is an `int64` count of minor units plus an ISO 4217 currency, everywhere: contracts
(`*_minor` fields, `long`), Go (`int64`, `money.Amount`), Postgres (`bigint` plus a `char(3)`
currency or the store's). Never a float, never a numeric with an implied scale. Amounts of
different currencies are never added; totals are kept per currency (`money.Totals`). Producers that
send decimal strings (the kiosks' JSON) are parsed with `money.ParseDecimal`, which refuses more
decimal places than the currency has rather than rounding.

## Gate

`C5-money`: no float field named like money in Go; no float or numeric money column in a
migration.
