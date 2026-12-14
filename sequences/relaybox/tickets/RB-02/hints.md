- Every write to a subscription, or to a table that belongs to one, runs in a store transaction
  that records the change in the outbox and bumps the subscription's version; the gate rejects a
  write outside one. Workers keep subscriptions and endpoints cached and reload them only when a
  job carries a newer version, through one loader: whatever a request needs from the subscription
  has to be loaded there.
- The API only grows: new fields get new numbers, the Go code is regenerated from the protos, and
  the API lock records each compatible change. An update call changes exactly the mask's paths,
  and each path must be mapped, or it is refused.
- Bad input is reported with field violations naming the field path, like
  `subscription.headers[2].name`.
- Secret values are sealed in Go before they are stored, with additional data naming the table,
  the tenant and the row; every sealed column is listed in `db/sealed.yaml`, and a read never
  returns one. A new table is a new migration, and migrations are checksummed.
- The signing spec already defines signed headers: lower-cased `name:value` lines, sorted, in the
  canonical string, and their names in `X-Relay-Signed-Headers`. Go's HTTP client rewrites header
  names (`x-acme-env` becomes `X-Acme-Env`), so lines built from a request's header keys do not
  match what the SDK computes. The sender and the SDK share test vectors, which a change to the
  format extends.
- A replay goes through the same sender, with what the subscription would send now.
