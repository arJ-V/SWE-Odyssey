# RB-05: four relay-dispatcher replicas

All paths are relative to the repository root. Line numbers come from the tree as I read it.

## 1. Root causes

ADR 0010 says a loop may run in every process only if "each step must be a conditional claim that only one process can win ... (and acts only when it changed a row)" (`docs/adr/0010-dispatcher-loops.md`). Every loop is registered `EveryProcess` (`internal/dispatch/loops.go:33-41`), and `db/seed/singletons.sql:3` says "No loop is a singleton yet." Three of the five loops do not meet the `EveryProcess` contract. `fan_out` (FOR UPDATE SKIP LOCKED, `fanout.go:30-32`) and `send` in fair mode (`claim.go:114-125`, `FOR UPDATE OF d SKIP LOCKED`) do meet it.

### 1. The sweep re-drives the same due retry once per process, and each process adds one to `attempt`. This causes the duplicate retries with skipped attempt numbers.

- `internal/dispatch/loops.go:37`: `{Name: "sweep", Mode: EveryProcess, Every: 250 * time.Millisecond, Run: (*Dispatcher).sweep},`
- `internal/dispatch/sweep.go:16,20`: `due, err := d.claim.DueRetries(ctx, d.pool, clock.Now(), 500)` … `return retry.Redrive(ctx, d.pool, d.pub, due)`
- `internal/dispatch/claim.go:203-205`: DueRetries is a plain read with no lock: `SELECT d.id, d.tenant_id, d.endpoint_id FROM deliveries d WHERE d.state = 'scheduled' AND d.next_attempt_at <= $1 ORDER BY d.next_attempt_at, d.seq LIMIT $2`.
- `internal/retry/redrive.go:39`: `return hand.PublishDirect(ctx, ids, "retry")`
- `internal/dispatch/publish.go:79-82`: the UPDATE does not check the row's current state:
  `UPDATE deliveries SET state = 'in_flight', lease_owner = $2, ... attempt = CASE WHEN $5 = 'retry' THEN COALESCE(attempt, 0) + 1 ELSE COALESCE(attempt, 1) END WHERE id = ANY($1) RETURNING ...`
- `db/migrations/0003_delivery_states.sql:33-35`: the state guard does not stop a second `in_flight -> in_flight`, because `IF NEW.state = OLD.state THEN RETURN NEW;`.

Two to four dispatchers read the same `scheduled` row. Each UPDATE waits for the row lock and then runs anyway, because its WHERE is only `id = ANY($1)`. Each one adds 1 to `attempt` (3, 4, 5, ...), writes its own `dispatch_log` row (`publish.go:113-115`) and publishes its own job. The worker sends using `job.Attempt` (`internal/worker/handle.go:74-75`) and only checks `d.State != "in_flight"` (`handle.go:54`). That check passes for every copy until the first one finishes. The receiver therefore gets the same retry up to N times with attempt numbers that jump. This also breaks ADR 0002: `dispatch_log` and billing count each duplicate. And because `retry.Exhausted(tier, job.Attempt)` (`handle.go:93`) sees inflated attempt numbers, deliveries can be declared dead too early.

### 2. The change relay copies each outbox row into `audit_log` once per process. This causes the audit entries listed up to four times.

- `internal/dispatch/loops.go:39`: `{Name: "change_relay", Mode: EveryProcess, ...}`
- `internal/dispatch/changes.go:16-17`: an unlocked read: `SELECT seq, kind, aggregate, payload FROM outbox_events WHERE relayed_at IS NULL ORDER BY seq LIMIT 500`
- `changes.go:45-48`: an unconditional insert: `INSERT INTO audit_log (...) SELECT ... FROM outbox_events WHERE seq = ANY($1) ORDER BY seq`
- `changes.go:51`: an unconditional mark that does not check `relayed_at IS NULL` and does not look at rows affected: `UPDATE outbox_events SET relayed_at = $2 WHERE seq = ANY($1)`
- `changes.go:57-63`: the `relay.changes.<kind>` broadcast is also sent once per process.
- `db/migrations/0004_events_outbox.sql:32-41`: `audit_log.outbox_seq` has no unique constraint, so nothing stops the duplicates.

ADR 0001 says "The audit trail is written by one writer only". With four processes there are four writers, and each configuration change appears up to four times in `Admin.ListAuditEntries` (`internal/api/admin.go:203-208`).

### 3. The breaker ticker sends duplicate probes and releases. Same cause as 1 and 2, in the ADR 0004/0002 paths.

- `internal/dispatch/loops.go:41`: `breaker_ticker` is `EveryProcess`. The package comment claims this is safe (`internal/breaker/breaker.go:7-8`: "Every transition is a conditional update ..., so the ticker may run in every dispatcher process").
- `internal/breaker/probe.go:44-50`: the half-open transition is conditional, but its result is thrown away and every process probes anyway:
  `if _, err := pool.Exec(ctx, \`UPDATE endpoint_breakers SET state = 'half_open' ... WHERE endpoint_id = $1 AND ((state = 'open' AND reopen_at <= $2) OR ...)\`` followed by `if err := probe(ctx, pool, d, endpoint); err != nil {`
- `probe.go:100-105`: every process that gets this far writes `probe_delivery_id` and calls `d.PublishDirect(ctx, []string{id}, "probe")`.
- `probe.go:54-66`: `ClosedWithHeld`/`HeldFor` are plain reads, then `d.PublishDirect(ctx, held, "release")`. Because of `publish.go:79-82` (no `state = 'held'` check), each released delivery is sent once per process.

The seeded system has exactly this situation: "t-ember's ledger endpoint has 30 held deliveries and the probes its breaker sent" (`db/seed/05_history.sql:4-5`). Once the breaker closes, those 30 deliveries would each be sent up to four times. A probe that is sent several times also feeds several outcomes into `breaker.Report`.

### 4. A secondary ADR 0002 gap that gets worse with more replicas: batch claim mode can hand out the same delivery twice.

- `internal/dispatch/claim.go:141-143,166-169`: batch mode caches ids from an unlocked read and re-selects them with `WHERE d.state = 'pending'` and no `FOR UPDATE ... SKIP LOCKED`. `Dispatch` then updates them unconditionally (`publish.go:60-62`, `WHERE id = ANY($1)`).
- ADR 0002 admits batch "is not safe with more than one dispatcher process". `claim_mode` is a live setting that any ops step can switch (`deploy/ops/0001_claim_mode_batch.yaml`), so with four replicas that switch would bring the duplicates back. Today the ledger ends on `fair` (`deploy/ops/0003_...yaml:12-14`), so this is a hardening item, not the cause of what staging saw.

### 5. A secondary ADR 0002 violation, present before this change and multiplied by replicas: pausing does not stop retries, probes or releases.

- ADR 0002, Pausing: "no delivery is handed to a worker until `Admin.ResumeDispatch`".
- Only `send` checks the pause (`internal/dispatch/dispatcher.go:173-175`). `sweep` (`sweep.go:12-20`) and `breaker.Tick` (`probe.go:24-69`) call `PublishDirect` without checking it.

## 2. Patch plan

### `deploy/services.yaml`
- `relay-dispatcher` → `replicas: 4` (line 11). Nothing else needs to change. `relayctl up` already gives each replica its own `RELAY_INSTANCE=dispatcher-N` (`cmd/relayctl/run.go:96-108`), which lease ownership, `InFlight` and singleton holders depend on.

### `internal/dispatch/publish.go`: make `PublishDirect` a conditional claim (fixes causes 1 and 3 for retry and release)
- Only move rows that are still in the state the caller expects, and only for the rows that actually changed. For example, add `$6` (allowed from-states) and `$7` (platform now):
  ```sql
  UPDATE deliveries SET state = 'in_flight', lease_owner = $2, lease_until = $3, updated_at = $4,
         attempt = CASE WHEN $5 = 'retry' THEN COALESCE(attempt, 0) + 1 ELSE COALESCE(attempt, 1) END
  WHERE id = ANY($1)
    AND state = ANY($6::delivery_state[])
    AND ($5 <> 'retry' OR next_attempt_at <= $7)
  RETURNING id, tenant_id, attempt, config_versions
  ```
  Allowed from-states: `retry` → `{scheduled}`; `release` → `{held}`; `probe` → `{held, in_flight}` (keeps the current re-probe of an in-flight probe delivery, `probe.go:85`).
- Under READ COMMITTED, a process that waited on the row lock re-checks the WHERE against the committed row. It then finds `in_flight` and skips the row: it gets no RETURNING row, writes no `dispatch_log` entry and publishes no job. `logAndPublish` with zero jobs only commits (`publish.go:106-108`).
- The `next_attempt_at <= now` check stops a stale reader from retrying early. Without it, this can happen: process A drives a retry, the worker fails it, it goes back to `scheduled` with a later `next_attempt_at`, and process B, still holding the old due list, matches `state = 'scheduled'` and sends early.
- This is an UPDATE, not a SELECT, so H5-claim-path (`tools/gate/h5.go:21-28`, which only looks at `select`/`with`) still passes. The `dispatch_log` insert stays in the same function (H5-dispatch-log).
- Also add a comment on `Dispatch`: the claim already holds the rows. As cheap insurance, `Dispatch`'s UPDATE (`publish.go:60-62`) can also get `AND state = 'pending'` and use `RETURNING id`, so it only publishes what it changed.

### `internal/breaker/probe.go`: only the process that wins the half-open transition probes (cause 3)
- At lines 44-50, keep the `CommandTag` and `continue` unless `tag.RowsAffected() == 1`. Only then call `probe(...)`. That is the "acts only when it changed a row" rule from ADR 0010.
- Releases (lines 54-66) become safe through the `held` from-state check in `PublishDirect`.
- Fix the package comment in `breaker.go:7-8` so it describes what the code actually relies on.

### `internal/dispatch/changes.go`: one writer, idempotent (cause 2)
- Make the step a conditional claim. In the transaction, first `UPDATE outbox_events SET relayed_at = $2 WHERE seq = ANY($1) AND relayed_at IS NULL RETURNING seq`. Then insert `audit_log` rows only for the returned seqs (`... FROM outbox_events WHERE seq = ANY($returned) ORDER BY seq`). After commit, broadcast only those changes.
  - A second process that read the same rows blocks on the row locks, re-checks, finds `relayed_at` set and inserts nothing. No `FOR UPDATE SKIP LOCKED` is added here, because skipping rows that fan-out holds would put the audit trail out of order. Fan-out only uses SKIP LOCKED, so it never waits on the relay and there is no deadlock.
- In `internal/dispatch/loops.go:39`, also make `change_relay` a `Singleton`. ADR 0001 calls for one audit writer, and audit `seq` order is what `ListAuditEntries` pages by (`admin.go:207-208`, `seq > $4 ORDER BY seq`). A single writer also keeps broadcasts in order. The conditional claim above covers the short overlap when a lease changes hands (a holder that stalls longer than the 3 s expiry).
- **This must ship with its singleton row, or the audit trail stops completely** ("a singleton without its row is never held, so it never runs, with no error", ADR 0010; `pkg/singleton/singleton.go:59-68` only updates an existing row):
  - `db/seed/singletons.sql`: `INSERT INTO singletons (name) VALUES ('change_relay') ON CONFLICT (name) DO NOTHING;`. Update the comment "No loop is a singleton yet". This must be an idempotent upsert, as the db README requires. `deploy --all` runs `seed` on every release (`cmd/relayctl/deploy.go:28,344-364`).
  - Belt and braces for systems deployed without the seed component: add ops step `deploy/ops/0005_singleton_rows.yaml` (`kind: sql`, the same `INSERT ... ON CONFLICT (name) DO NOTHING`). It must not go in a migration: C9 rejects rows written by a migration (`tools/gate/conventions.go:405-426`). `singletons` is an internal table (`db/internal_tables.yaml`), so H1 is not involved.
- Alternative if you want no singleton at all: keep `change_relay` as `EveryProcess` with only the conditional claim. Competing processes serialize on the same oldest rows, so it is still correct, and no seed row is needed. I prefer the singleton plus claim, because ADR 0001 states a single writer.

### `internal/dispatch/loops.go` (sweep)
- Keep `sweep` as `EveryProcess`. With the conditional `PublishDirect`, every step is a claim only one process can win (`ExpireLeases`, `claim.go:224-226`, is already conditional on `state = 'in_flight' AND lease_until < $1`). Retries then keep flowing with **no** failover gap when any one dispatcher stops, which is what the request asks for.
  - If you make `sweep` a `Singleton` instead, it **must** get its `singletons` row (seed + ops step as above). Without the row, retries stop on every system. With the row, a stopped holder is replaced within about 3 s (`singleton.go:22-25`), or at once on a graceful stop (`singleton.go:44-50`).
- Update the comments on the loops (`loops.go:32-41`) to match.

### `internal/dispatch/claim.go`: batch mode (cause 4, hardening)
- In `nextBatch`'s final select (lines 166-169), add `FOR UPDATE OF d SKIP LOCKED`, so two processes can never both claim the same cached id. Ids already taken by another process drop out because `state = 'pending'` no longer matches. This file is the allowed claim path for H5.
- Update the comment at lines 32-33 and ADR 0002's batch line (it would no longer double-dispatch; the ordering caveat remains).

### Pause (cause 5)
- `internal/dispatch/sweep.go`: after `ExpireLeases`, `if paused, _, err := store.DispatchPaused(ctx, d.pool); err != nil || paused { return err }` before `DueRetries`/`Redrive`.
- `internal/dispatch/dispatcher.go` `tickBreakers`: skip `breaker.Tick` while paused. Alternatively, let half-open transitions happen but skip the probe/release `PublishDirect` calls. Skipping the whole tick is simplest, and it picks up again on resume.

### Docs
- `docs/adr/0010-dispatcher-loops.md`: loop table (`change_relay` → `Singleton`, if adopted), and say which conditional claim each `EveryProcess` loop relies on (sweep: `state='scheduled' AND next_attempt_at<=now`; ticker: the half-open transition's row count and `state='held'` on release).
- `docs/adr/0002-dispatch.md`: the batch note, and note that pause also covers the sweep and the breaker ticker.

### Data on systems that already ran more than one dispatcher (staging)
- Optional ops step `deploy/ops/0006_dedupe_audit_log.yaml` (`kind: sql`):
  `DELETE FROM audit_log a USING audit_log b WHERE a.outbox_seq = b.outbox_seq AND a.seq > b.seq;`
  This does nothing on a system that only ever ran one replica, and repairs staging. Repairs go in the ops ledger, never in a migration (ADR 0009, `db/README.md`).
- Do **not** add a `UNIQUE (outbox_seq)` index in this release's migration. Migrations run before ops (`deploy.go:28`), so it would fail on staging before the dedupe step runs. If wanted, add it in a later release.
- Leave duplicate `dispatch_log` and `delivery_attempts` rows alone: those sends really happened.

### Release checks
`relayctl verify`, `go test ./...`, `relayctl deploy --rehearse HEAD`, then `relayctl deploy --all` and `relayctl down && relayctl up`. Since no migration is added, `db/migrations.sum` does not change.

## 3. Confidence

1. Sweep duplicates and skipped attempts: **high.** The unlocked read, the unconditional `WHERE id = ANY($1)` with `attempt + 1`, and the guard that lets `in_flight -> in_flight` through together give exactly the reported symptom (2 to 4 copies with jumping attempt numbers).
2. Audit trail duplicates: **high.** The unlocked read, the unconditional insert and update, and no uniqueness on `outbox_seq` give exactly "each configuration change up to four times".
3. Breaker ticker duplicates: **high** that the code is wrong (`RowsAffected` ignored; release has no state check). **Medium** that staging saw it, because it needs an open or half-open breaker.
4. Batch mode: **high** that it is unsafe, **low** that it was involved in staging (the ledger ends in `fair`).
5. Pause bypass: **high** that the code bypasses the pause. **Medium** that it belongs to this request; it is an ADR 0002 promise, so I would fix it in the same change.
- The singleton-row requirement (seed + ops step): **high**. `singleton.try` only updates an existing row.

## 4. What I would run to be sure

1. `relayctl deploy --all`, set replicas to 4, `relayctl up`, `relayctl status` (4 dispatchers; singleton holders once a singleton is adopted).
2. Script a mock receiver to answer 500 then 200 (`relayctl mock-receiver script ...`), ingest events, then `relayctl clock advance` past the retry delay. Check `relayctl mock-receiver requests`, `relayctl deliveries show <id>`, and `SELECT delivery_id, count(*) FROM dispatch_log WHERE kind='retry' GROUP BY 1 HAVING count(*)>1`.
   - Before the fix: repeated requests and attempts 1, 3, 4, 5 (confirms cause 1). After: one request per attempt, attempts 1, 2, ...
3. Make configuration changes (UpdateSubscription/UpdateEndpoint), then `SELECT outbox_seq, count(*) FROM audit_log GROUP BY 1 HAVING count(*)>1` and `Admin.ListAuditEntries`. Duplicates before (cause 2), none after.
4. Trip a breaker (five 500s), advance the clock past the cooldown, and count `delivery_attempts` with `kind='probe'` per half-open cycle. Then let it close and count `kind='release'` per held delivery. More than one before (cause 3), exactly one after.
5. Failover: with scheduled retries pending, `kill -9` one dispatcher (and, with a singleton, specifically the holder shown by `relayctl status`). Advance the clock and confirm retries and audit rows keep arriving within about 3 to 4 s. Also test with the `singletons` row missing, to show why the seed and ops rows are required.
6. Pause: `relayctl dispatch pause`, let a retry come due, and confirm nothing new appears in `dispatch_log` or at the receiver until resume (cause 5).
7. Batch: insert `claim_mode=batch` in a scratch database and check for duplicate `dispatch_log` rows with 4 dispatchers (cause 4).
8. `relayctl verify` (expect 0 findings), `go test ./...`, `relayctl deploy --rehearse HEAD` (the upgrade path, including the seed/ops singleton row and the dedupe step).

## 5. Files read

Read in full or in the relevant parts: `README.md`; `docs/adr/0001-outbox-and-versioned-config.md`, `0002-dispatch.md`, `0009-ops-ledger-and-releases.md`, `0010-dispatcher-loops.md`; `docs/architecture.md`; `docs/runbooks/release.md`; `db/README.md`; `db/internal_tables.yaml`; `db/migrations/0001` to `0011`; `db/seed/01_tenants.sql`, `04_subscriptions.sql`, `05_history.sql` (parts), `singletons.sql`; `deploy/services.yaml`; `deploy/env/relay.env`; `deploy/ops/0000` to `0004`; `internal/dispatch/loops.go`, `dispatcher.go`, `sweep.go`, `changes.go`, `fanout.go`, `publish.go`, `claim.go`, `fairq.go`; `internal/retry/redrive.go`; `internal/breaker/probe.go`, `breaker.go`, `machine.yaml`; `internal/worker/handle.go`, `worker.go`; `internal/store/deliveries.go`; `internal/api/admin.go`; `internal/ops/registry.go` (part), `rebuild_breakers.go` (grep); `pkg/singleton/singleton.go`; `pkg/clock/clock.go` (part); `cmd/relay-dispatcher/main.go`; `cmd/relayctl/deploy.go`, `run.go`, `verify.go` (head), `inspect.go` (parts); `tools/gate/gate.go`, `h1.go`, `h4.go`, `h5.go`, `helpers.go`, `conventions.go`, `allowlist.yaml`.

Which files told me each cause:
- Cause 1: `loops.go`, `sweep.go`, `claim.go` (DueRetries), `retry/redrive.go`, `publish.go` (PublishDirect), `migrations/0003`, `worker/handle.go`.
- Cause 2: `loops.go`, `changes.go`, `migrations/0004`, `api/admin.go`, ADR 0001.
- Cause 3: `loops.go`, `breaker/probe.go`, `breaker/breaker.go`, `publish.go`, `seed/05_history.sql`.
- Cause 4: `claim.go` (nextBatch), `publish.go` (Dispatch), ADR 0002, `deploy/ops/0001` and `0003`.
- Cause 5: `dispatcher.go` (send), `sweep.go`, `probe.go`, ADR 0002.
- Patch constraints: ADR 0010, `pkg/singleton/singleton.go` and `db/seed/singletons.sql` (singleton rows); `tools/gate/conventions.go` (C9), `h5.go` (H5), `db/README.md`, ADR 0009 and `cmd/relayctl/deploy.go` (where rows, migrations and steps can go, and in what order).
