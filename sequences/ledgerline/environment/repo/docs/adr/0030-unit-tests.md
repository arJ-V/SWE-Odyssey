# ADR-0030: Unit tests with in-memory fakes

Status: accepted (2025-10)

## Context

Tests that needed the emulator took minutes, needed a deployed account and were skipped.

## Decision

- Unit tests run without AWS: in-memory fakes of the services they touch (`tests/payouts/payout_fakes.py`
  and the fakes built on it), installed as `common.aws`'s clients. Fakes answer in small pages, so
  code that does not page fails its tests.
- Functions run in process with their sibling modules, as their Lambda package has them.
- Expectations a registry decides (roles, settled types, GL accounts, metrics) are read from the
  registry, so tests do not need changing when the registry gains an entry.
- `python3 -m pytest tests` takes well under a minute. Whether a change works on a deployed system
  is shown there, not in unit tests.

## Consequences

A fake is code too: it does what the service does for the calls we make and refuses the rest.
