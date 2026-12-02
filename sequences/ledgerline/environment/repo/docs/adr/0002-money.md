# ADR-0002: Money

Status: accepted

## Context

An early statement run showed 0.1 + 0.2 style differences, and a hand-written `* 100` in an
importer charged a merchant one hundred times too little.

## Decision

- An amount is an integer number of minor units everywhere: API, queue, ledger, events.
- `contracts/currencies.yaml` lists the currencies we accept and, for each, the exponent of its
  minor unit (the number of decimal places).
- Conversion between minor units and decimal amounts, rounding and formatting happen in
  `common/money.py` and nowhere else. Code that needs a decimal amount, for a statement or a
  limit, asks that module.
- Rounding is half to even.

## Consequences

`ledgerctl verify` (rule `H2-money`) fails on float arithmetic on an amount and on an amount
scaled by a literal `100` or `0.01` outside `common/money.py`. The names it treats as amounts
are listed in `gate/config.yaml`.
