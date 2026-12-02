# ADR 0006: Model and rule files are read by the functions themselves

Status: accepted

## Context

The state graph, the lines of business, the API models and the adjuster rotation are data, and we
want the functions to read the same files people review, not a copy generated at build time.
The Lambda runtime has no YAML library and we do not vendor one.

## Decision

- `model/` and `rules/` are packaged into every function beside `common/`.
- The functions read YAML with `common/yamlish.py`, which understands a small subset: nested
  mappings by two-space indentation, scalars, one-line lists (`[a, b]`) and lists of plain values
  with `-`. Dates and anything else a YAML parser would turn into a special type are written as
  quoted strings.
- CSV files (`rules/routing.csv`, `rules/fraud_bands.csv`) are read with the standard library.

## Consequences

- `claimctl verify` (`H0-model-files`) loads every YAML file in `model/` and `rules/` both ways and
  fails when the results differ or the subset loader refuses the file.
- A change to these files reaches a function only when the function is deployed again, because
  the files travel in its package.
