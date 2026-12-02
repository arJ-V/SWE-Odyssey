# ADR 0005: Event time, not arrival time

Status: accepted

## Context

Events reach us out of order. Vans upload when they are back in coverage, some depots upload
every few hours, and the two shards of the stream are read independently. The order in which we
receive events says little about the order in which they happened.

## Decision

- Events are ordered by **when they happened**: `occurred_at`, then `source`, then the scanner's
  sequence number. This is the order of the history sort key.
- A parcel's **state reflects the event with the greatest position in that order**, not the
  event that arrived last.
- **History is append-only.** Every valid event is stored, whenever it arrives. An event that
  arrives late, when the state already reflects a later event, is history only: it takes its
  place in the history and leaves the state alone. It cannot be judged by the status graph,
  which only knows where the parcel is now, so it is not quarantined either.
- Storing the same event twice is storing it once.

## Consequences

- Anything that shows or compares events uses the event order, never the order of arrival.
- Writers of the state must be safe against each other: two events for one parcel can be
  processed at the same moment.
