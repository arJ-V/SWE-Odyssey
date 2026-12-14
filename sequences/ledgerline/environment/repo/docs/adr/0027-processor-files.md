# ADR-0027: Processor files and exceptions

Status: accepted (2025-10)

## Context

The processor's settlement report was matched to captures (ADR-0017), but a mismatch was a row in
`processor_recon` that nobody owned, and the processor's fee and dispute reports were read by hand.

## Decision

- Every processor file is read by `ll-processor-files` and logged in `processor_files`, once per
  body: the same body again is not read twice; a corrected body under the same name is.
- A file missing a column we read is refused whole and logged as refused; an unreadable row is
  reported with its line number.
- Each failed check opens an exception in `processor_exceptions` with the teams that own its kind.
  A later file in which the check passes clears it. People investigate, note, resolve or accept.
- Refund and dispute types are read from the posting rules' legs, never listed in this function.

## Consequences

Open exceptions are the processor work list. A new transaction type reaches the reports when the
function is deployed with its posting rule.
