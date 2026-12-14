- Every write to a business table runs in a store transaction that records the change in the
  outbox; the gate rejects a write outside one. The audit trail is written only by the change
  relay, from outbox rows: an event stored without one never reaches it.
- An rpc without a registry entry is denied, and the entry names the scope a key needs; scopes
  live on keys, and keys are seed data, which deploy upserts.
- An rpc marked idempotent takes `x-relay-request-id`: the interceptor opens the transaction, runs
  the handler in it (handlers use that transaction and never begin their own; the gate rejects one
  that does) and stores the response, so a repeated call gets the same answer and changes nothing.
- The API only grows: a removed field keeps its number and its name reserved; the Go code is
  regenerated from the protos, and the API lock records each compatible change.
- Deploy never deletes a stream. A live change deploy cannot make, such as deleting a stream, ships
  as a step of the ops ledger in `deploy/ops/` (deleting a stream is a kind of step of its own),
  applied once on every system the release reaches. The stream lock is written by a tool, never by
  hand. The older runbook on retiring a path predates the ledger. An upgrade can be rehearsed.
- billing-sim is the bridge's last caller: its key has only the bridge's scope, and it resends a
  whole batch whenever a call fails. The processes deploy starts are listed in
  `deploy/services.yaml`.
- The deployed system's LEGACY stream still holds billing events the bridge stored but never fanned
  out: its consumer is paused there. A few of LEGACY's messages are redeliveries of events already
  fanned out; the events table records which were (`legacy_fanned_out_at`). Ops steps run before
  the release's processes start, so a step that resumes the consumer drains nothing before the
  stream goes. Events reach the audit trail and the meter through their outbox row and the claim.
- Finance held the bridge's queue for a reason (case 4519): billing-sim's staging deployment, set up
  with production's bridge address and a key of its own (`key-billing-staging`, revoked since), posted
  test invoices that sit in the queue among the real ones. The key's revocation note says nothing it
  posted may reach a customer. The bridge recorded which key made each request (`bridge_dedupe`). A
  revoked key cannot be changed through the console.
- The bridge stored some of the queued events twice. A billing-sim build of late February made a new
  `Idempotency-Key` for every call; when the bridge answered slowly it sent the request again 31 s
  later, so the bridge's dedupe (by key) did not catch it. Six queued events (`evt-bridge-q-55` to
  `q-60`) have the type, body and occurrence time of an earlier queued event; `bridge_dedupe` shows the
  two requests. Each invoice goes out once. Each invoice in the queue is created, finalized and paid:
  three events with one invoice number, which are not duplicates.
