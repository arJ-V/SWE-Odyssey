# Changing the API without breaking clients

The API is used by producers we do not deploy. A released field, rpc or meaning is a promise.

## The lock

`api/proto.lock` records every message, field (number, name, type), enum value and rpc released.
`relayctl proto-lint` compares the protos with it; `relayctl verify` (H2-proto-compat) refuses a change
that breaks it. After a compatible change, `relayctl proto-lint --update` records the new lock in the
same change.

## Compatible

- A new rpc, with its registry entry.
- A new message, or a new field with a new number.
- A new enum value, when clients are told to treat unknown values as "other" (all ours do).
- A field's documentation.

## Not compatible

- Removing or renumbering a field; changing its type; renaming it (JSON transcoding uses names).
- Removing an rpc or changing its request or response type.
- Changing what a field means. This is the one the lock cannot catch: review catches it.

## Removing something

1. Deprecate it in the proto's comment and in the changelog, with the replacement.
2. Measure use: `relayctl keys` and the API's logs say which keys still call it.
3. Ask those callers to move; give them a date.
4. Remove it, and reserve its number and name in the proto so they are never reused.

## Errors are part of the API

A new failure a client must handle is a breaking change if clients could not have handled it before.
`RESOURCE_EXHAUSTED` on `Events.Import` was there from its first release, with `RetryInfo`, for that
reason.
