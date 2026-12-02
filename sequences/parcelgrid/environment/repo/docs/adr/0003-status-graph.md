# ADR 0003: The status graph

Status: accepted

## Context

A parcel is in exactly one status. Scanners are unreliable narrators: a van's handheld may
report "delivered" for a parcel that was returned to the shipper yesterday. We want impossible
journeys to be visible to operators and never to reach customers.

## Decision

- `model/status_graph.yaml` lists the statuses, the statuses a parcel may start in, and for each
  status the statuses that may follow it. An event's `type` is the status it reports.
- An event that would move a parcel along an edge the graph does not have is **quarantined**: it
  goes to `quarantine-queue` with the reason `illegal_transition`, and it is never written to
  the table (`runbooks/quarantine.md`).
- A status is more than a node in the graph. The tracking API has to know how to show it
  (`services/tracking/presentation.yaml`) and the notifier has to know whether and how to
  announce it (`services/notifier/templates.yaml`), and scanners need an event schema for it.

`gridctl verify` (rule `H3-status-graph`) checks the graph against all of these.

## Consequences

- Adding a status touches the graph, the event schema, the presentation map and the templates.
- The graph judges an event against where the parcel is when the event advances it; see
  ADR 0005 for events that arrive late.
