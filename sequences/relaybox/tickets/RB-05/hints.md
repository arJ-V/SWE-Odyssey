- Replicas are separate processes. The dispatcher's processes and their settings live in
  `deploy/services.yaml`.
- Every dispatcher loop is registered either to run in every process or as a singleton. A
  singleton runs only in the process holding its row of the singletons table, a lease on real
  time renewed every second and expiring after 3 s, so another process takes over within seconds.
  The rows come from `db/seed/singletons.sql`; a singleton without its row never runs, with no
  error. A loop that runs in every process must make each step a conditional claim that only one
  process can win.
- The sweep does not dispatch through the claim: the helper it calls in `internal/retry` hands due
  retries to the workers directly, outside the fair claim, the in-flight cap and a pause.
- Only the claim selects deliveries to dispatch. In fair mode it serves every tenant with due work
  its share per round, within each process's in-flight cap, and every dispatch is appended to the
  log the fairness report reads. Pausing dispatch stops the claim.
- The audit trail is written only by the change relay, from outbox rows.
- A delivery's state changes only along the transitions listed in the transitions table; a
  trigger refuses any other with error RB001. A new transition is a migration.
- Each retry is the delivery's next attempt: its attempt number is the previous one plus one, and
  it is due when the retry schedule says, on the platform clock. Leases and singletons use real
  time.
- Seed data is applied by every deploy, as upserts.
- The deployed system's singletons table may already hold rows for loops that become singletons,
  with holders and leases of their own. A seed upsert that does nothing on conflict keeps them as
  they are; a lease that never expires is never taken over. `relayctl status` shows each lease.
- The same retired dispatcher (`dispatcher-b`) still holds some deliveries in flight on the deployed
  system, under a lease that never expires: the sweep expires a lease only once it has run out, so
  they are never sent again. A row change on every system is a step of the ops ledger.
