# ADR 0007: events have contracts

**Status:** accepted (no publisher yet)

**Decision.** When this service publishes events, it does so on its own EventBridge bus,
`mf-events`, with source `mf.pricing`, and every event type has a versioned contract:

- `contracts/events/<DetailType>.v<N>.json` is a JSON Schema for the event's `detail`
  (`type: object`, `properties`, `required`, `additionalProperties: false`), with
  `"x-detail-type"` and `"x-version"` naming what it describes and a required `schema_version`
  property whose `const` is `N`.
- Code publishes through `common/events.py` only: `events.publish("<DetailType>", <N>, detail)`.
  The publisher adds `schema_version` and sends the event. `feedctl verify` (rule
  `H6-event-contracts`) rejects a `put_events` call anywhere else and a `publish` whose detail
  type and version have no contract.
- A change that existing consumers could trip over (a field removed, a type widened, a new
  meaning) is a new version with its own file; the old file stays while anything still publishes
  or consumes it.

**How the bus behaves.** Entries sent in one `PutEvents` call are delivered to targets in no
particular order. Consumers of pricing events care about order (the last price wins), so the
publisher sends one event per call, and code that emits several events emits them one after the
other in the order they happened. Delivery is at least once.

**Consequences.** The bus and its rules are created by the component that first needs them.
Amounts in events are minor units; instants are ISO-8601 UTC.
