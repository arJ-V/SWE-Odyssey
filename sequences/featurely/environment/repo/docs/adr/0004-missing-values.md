# ADR 0004: Missing values

Status: accepted (2025-05)

## Context

The churn model was trained on rows where a customer without orders had an average basket of 0, and
scored on rows where the same customer had the median basket: training filled one way, the export
another.

## Decision

Each feature version has one `missing_value_policy`, frozen when the version is published, and it
governs every path a value takes:

| Policy | A missing value becomes |
|---|---|
| `zero` | 0 of the version's dtype |
| `null` | no value (None in Python, NULL in SQL) |
| `constant` | the version's `fill_value`, of its dtype (`customer_avg_basket_30d@1`: 4150.0, the median basket in minor units when it was published) |

- `featurely/policy.py` is the only code that fills: `sql_fill()` for SQL (training sets, parity),
  `fill()` for Python. Nothing else coalesces a feature column (H4-policy).
- When is a value missing: for a batch version, ADR 0002's serving rule (no run in force, the entity
  absent from it, or a NULL value); for a streaming ratio, when its denominator is 0.
- Consumers read values the SDK has filled and never fill themselves: they do not import
  `featurely.policy` and do not ask the SDK for unfilled values (H4-policy). The SDK returns filled
  values by default.

## Consequences

- Changing a version's policy changes its meaning: a new version.
- A model can rely on every input being present unless the version's policy is `null`.
