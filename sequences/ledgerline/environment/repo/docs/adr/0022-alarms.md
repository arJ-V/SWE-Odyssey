# ADR-0022: Alarms

Status: accepted (2025-11)

## Context

Problems were noticed by finance or by merchants: a dead letter found days later, a refused report
found at month end. Alarms made by hand in one account were missing in the next and named
functions that no longer existed.

## Decision

- Alarms are made by the `observability` component (`deploy/components/observability.py`), deployed
  after every function, and named `ll-alarm-...`. A deploy creates what is missing, updates what
  changed and removes alarms of ours that the repository no longer defines.
- Every function gets an errors and a throttles alarm; the posting queues get a dead-letter and an
  age alarm; a few functions' own metrics get alarms where the metric means someone must act.
- Every alarm notifies the SNS topic `ll-alarms` when it fires and when it recovers, and names its
  section of `docs/runbooks/observability-alarms.md`. No alarm without a section.
- Missing data does not alarm. Whether a scheduled run happened is answered by its own record.
- An endpoint that offers no CloudWatch or SNS (a development emulator) gets no alarms; the deploy
  says so and carries on.

## Consequences

Changing a threshold is a change to the repository and a deploy. A new function is covered by the
next deploy of `observability`; a removed one stops alarming.
