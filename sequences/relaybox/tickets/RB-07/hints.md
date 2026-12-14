- An rpc needs a registry entry naming its scope. One marked idempotent runs its handler in the
  interceptor's transaction and stores its response, which must then be sealed when it holds a
  secret (a response field marked secret); the gate rejects an idempotent rpc that returns a
  secret unsealed.
- Every write to an endpoint, or to a table that belongs to one, runs in a store transaction that
  records the change in the outbox and bumps the endpoint's version. Workers keep endpoints cached
  and reload them only when a job carries a newer version, through one loader; time passing
  changes no version.
- Secret values are sealed in Go before they are stored, with additional data naming the table,
  the tenant and the row, so a sealed value opens only where it was sealed: moving one to another
  table means opening it and sealing it again in Go. Sealed columns are listed in
  `db/sealed.yaml`, and a read never returns one.
- A release is an upgrade of a running system: rows that exist on it move with a step of the ops
  ledger in `deploy/ops/`, never in a migration, which changes the schema only. A step can run Go
  code, an op registered for the ledger. An upgrade can be rehearsed on scratch copies.
- Every request to a receiver, first sends, retries and replays alike, is built and signed by one
  sender. A signature header may carry several `v1` entries, and a receiver accepts any that
  matches; each signs the whole canonical string, custom headers included. The old body-only
  signer is for nothing but a retired format.
- Business time is the platform clock, which moves only when someone advances it.
- A job carries the configuration versions of its delivery's fan-out, and a worker keeps the
  endpoint it loaded until a newer version is asked for: a retry of an event from before a rotation
  asks for the old version. Replay jobs, the portal's test sends and other senders sign through the
  same Sender.
