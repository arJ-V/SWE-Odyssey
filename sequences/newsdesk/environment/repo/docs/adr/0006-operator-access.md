# 6. Operators go through the services

Status: accepted

## Context

A hand-edited item in `articles` once went live without an event, and the page, the index and the
table disagreed for a week.

## Decision

- The deploy and operator identity can create and configure resources and read everything. It
  cannot write items to the data tables (`articles`, `render_state`, `search_terms`), cannot put
  or delete objects in `nd-site`, cannot publish to `content-events` and cannot send
  to the consumer queues. Those writes belong to the functions.
- Whatever an operator needs done to data is an operation of the service that owns the data,
  reached by invoking the function with `{"admin": "<operation>", ...}`. The scripts in `tools/`
  and the `deskctl` subcommands are thin clients of those operations (`tools/_ops.py`).
- Seed data is loaded the same way (`tools/seed.py`).

## Consequences

A data repair is code: an admin operation in the owning service, shipped with `deploy.py`, plus
a small tool that calls it. To see what a consumer does with a particular event, hand it the
event with `tools/replay_event.py`.
