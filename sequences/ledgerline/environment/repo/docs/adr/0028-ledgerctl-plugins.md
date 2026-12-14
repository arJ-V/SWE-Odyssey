# ADR-0028: ledgerctl plugins

Status: accepted (2025-09)

## Context

Every team wanted commands in `bin/ledgerctl`. One file edited by everyone became the most
conflicted file in the repository.

## Decision

- Commands are added as plugins in `bin/ledgerctl.d/`, loaded after ledgerctl's own subcommands. A
  plugin adds commands and never changes ledgerctl's own. `bin/ledgerctl` itself changes only for its
  own commands.
- A plugin acts as an operator team does: through the functions and the APIs, with the team named.
  Views may read the tables; no plugin writes a table directly. (`payout-bank simulate` writes a
  rail's test file into `ll-bank-inbound`, as the rail would; nothing else.)
- Each plugin has a row in `bin/ledgerctl.d/README.md` naming its runbook.

## Consequences

A plugin's command is as safe as the function or API behind it. Shared helpers live in `_` modules
that are not loaded as plugins.
