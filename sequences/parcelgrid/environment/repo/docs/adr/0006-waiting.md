# ADR 0006: Waiting

Status: accepted

## Context

Some of what we do happens "a while after" something else. The obvious tool, a delayed message
on a queue, stops working exactly when it matters: SQS will not delay a message for more than
900 seconds, and the waits the business asks for are measured in hours in production.

## Decision

- Nothing waits on a queue delay. `gridctl verify` (rule `H6-timers`) fails on code that sets one.
- A wait is a Step Functions execution: a state machine with a `Wait` state, started by the
  function that notices the thing to wait for.
- How long to wait is a parameter in `config/params.yaml`, in seconds, never a number in code.
  This environment uses short values; the production value is noted beside each parameter.
- An execution is named after the thing it waits for, so the name is the same every time the
  same thing is noticed.

## Consequences

- A component that waits brings its own state machine and role in its deploy component.
