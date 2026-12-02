# Event contracts

Every event the platform publishes on the `sy-events` bus has a contract here, named
`<DetailType>.v<N>.json`. `common/events.py` checks an event against its contract before sending
it and puts the contract version in the detail as `schema_version`.

A contract lists the required fields and, for each field, its type and (where it matters) the
values it may take. A field that is not listed is refused.

Consumers read events by `schema_version`. A published contract is therefore never edited: a
change to an event's fields or to the values a field may take is a new file with the next
version number, and the producer says which version it publishes. See
`docs/adr/0005-release-records-and-events.md`.

| Detail type | Versions | Published by |
|---|---|---|
| `ReleaseChanged` | 1 | the release pipeline, when a release attempt ends |
