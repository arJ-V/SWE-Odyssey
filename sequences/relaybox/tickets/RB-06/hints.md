- Every write to a subscription runs in a store transaction that records the change in the outbox
  and bumps the subscription's version. An update call changes exactly the mask's paths, each
  mapped, or it is refused; bad input is reported with field violations naming the field path.
- The API only grows: a new field or enum value gets a new number, the Go code is regenerated from
  the protos, and the API lock records each compatible change.
- A delivery's state is a database enum, and a trigger allows only the transitions listed in the
  transitions table, initial states included: a new state needs its enum value and its
  transitions. A new enum value can be used only after the transaction that added it has
  committed, and a migration runs in one transaction unless its first line says otherwise.
- Only the claim selects deliveries to dispatch, and every dispatch is appended to the log the
  fairness report reads, which records what was actually sent: a delivery decided not to be sent
  never gets an entry and never uses a tenant's share.
- A replay is exactly what the subscription would send now; a delivery it would not send now is
  not replayed.
- Four dispatcher processes run, as `deploy/services.yaml` says.
- Narrowing a subscription reaches deliveries already made and not yet sent: pending ones, scheduled
  retries and deliveries held behind a breaker. Each of those states needs its own transition to
  skipped, and nothing that skips them may go through the dispatch log.
- A delivery can be dispatched and not yet sent when its subscription narrows, among them an
  endpoint's half-open probe. The breaker stays half-open until its probe's outcome is known, and
  the ticker probes again only once no probe is out; the breaker's state is written only in
  `internal/breaker`.
- Two customers paused a subscription until they could choose its types; the ops ledger records what
  each asked for (`relayctl ops list`, steps 0014 and 0015: sub-birch-09 `return.*`, sub-fjord-10
  `invoice.*`, both to resume). Another subscription is paused by its customer for a reason of its
  own and stays paused. Changes to subscriptions on every system ship as an ops step, through the
  store, so each gets a new version and an audit entry.
