# ADR 0006: Operator tools call the platform, they do not write its data

Status: accepted

## Context

A script that fixed a counter by writing to the table directly once left the hourly numbers and
the archive disagreeing for a week. The deploy identity has since lost write access to the
stream, the aggregate tables, the incidents table, the alert topic and queue and the archive.

## Decision

- A script in `tools/` changes data in one of two ways: through a public API, or by invoking a
  function that owns the data (`fp-seeder` for the registry and the seed; maintenance functions
  for anything else). The function is deployed like any other, with its own role and policy
  file, so the change is reviewed and repeatable.
- A tool takes its inputs on the command line, prints what the function answered, and exits
  non-zero when the function failed.
- Every tool is described in a runbook under `docs/runbooks/`.
- `fleetctl verify` (rule `OPS-tools`) rejects a tool without a docstring or a runbook entry,
  and a tool that makes a DynamoDB, S3, Kinesis or Firehose write call of its own.
