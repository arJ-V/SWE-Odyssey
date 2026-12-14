# ADR 0008: Topics other teams own

Status: accepted (2026-01). Changelog at the end.

## Context

We consume topics we do not own: other teams create them, choose their partitions and configs,
register their schemas and evolve them on their own schedule, under their own compatibility
level. A deploy of ours must never change them, and our consumers must cope with whatever their
owners have actually written.

## Decision

1. **Declare them `managed: false` with their `owner`** in `topics/topics.yaml`. Deploy checks
   they exist and never creates, alters or deletes them. The cluster's owner records
   (`topic_owners`) say who owns each topic; deploy refuses to manage a topic another team owns:

   ```
   deploy: topics: <topic> is managed by <owner>; declare managed: false
   ```

2. **Read them through a reader schema of ours** (ADR 0001, point 7), checked against every
   version the owner registered (`streamctl check-schemas --reader`). Before mapping a topic you
   do not own, look at what is on it: `streamctl schemas show <subject> --versions`,
   `streamctl inspect <topic> --decode`, `streamctl inspect <topic> --scan`. The integration note
   in `docs/integrations/` is where the owner's intentions are written down; the registry and
   the topic are what they did.
3. **Their compatibility level is theirs** (often BACKWARD: new readers read old data, not the
   reverse). Our reader must read every version, old and new.
4. **Retiring a topic** we own: drain or migrate its consumers, delete it with a `topic.delete`
   step, and list it under `retired:` in `topics/topics.yaml`. Nothing may refer to it afterwards.

## Gate

`C7-retired`: no code under `cmd/`, `internal/` (outside `internal/ops`) or `pkg/`, and no
`deploy/services.yaml` entry, names a retired topic.

## Changelog

- 2026-01: first version.
- 2026-06: retirement (point 4).
