# ADR 0004: The metric layer and its consumers

Status: accepted (2025-08)

## Context

Finance's net revenue and the board's net revenue disagreed, and so did three versions of "active
accounts". Each dashboard computed its own.

## Decision

- A metric is one model, `models/metrics/mtr_<metric>`, with an entry in
  `models/metrics/_metrics__models.yml` declaring `meta.metric`, `period` (`month` or `week`),
  `filters`, `owner` and `grain`. It outputs `period_start`, `account_id`, its dimensions and `value`,
  and applies its filters with `dh_metric_filters('<metric>')`.
- A column named like a registered metric (`<metric>` or `<metric>_usd`) in a model that is not one of
  the metric's inputs is read from the metric's model.
- Every dashboard is an exposure (`models/exposures.yml`) whose `meta.columns` lists the columns it
  reads, each a documented column of one of its models. Every `mart_` model is exposed or marked
  `meta.internal: true`.

## Consequences

A number has one definition, and the dashboards that show it are known. ducklint's `H4-*` rules
enforce this; `DATA-311` waives the board's legacy net revenue until the rollup is retired.
