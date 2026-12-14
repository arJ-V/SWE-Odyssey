# RB-07: Endpoints.RotateSecret, static probe

This is a feature request, not a bug report. The "root causes" below are the places in the code that make rotation impossible today, plus the places where a straightforward implementation would quietly break the request's guarantees ("every request ... signed with both", "24 hours of system time", "at most two", "safe to retry", existing endpoints keep working).

## 1. Root causes

1. **The API, the registry and the storage all assume one secret per endpoint, and nothing can replace it.**
   - `api/relay/v1/endpoints.proto:12-18`: the service has only `CreateEndpoint`, `GetEndpoint`, `ListEndpoints` and `UpdateEndpoint`. There is no `RotateSecret` and no `RotateSecretRequest` or `RotateSecretResponse`.
   - `api/rpc_registry.yaml:20-23`: there is no `Endpoints.RotateSecret` entry, and `internal/auth/interceptor.go:25-27` denies any rpc without one (`"rpc %s has no registry entry"`).
   - `db/migrations/0002_endpoints_subscriptions.sql:18-19`: `secret_sealed bytea NOT NULL,` / `secret_key_id text NOT NULL,`. This is one slot, with no place for a previous secret or its expiry.
   - `internal/store/endpoints.go:60`: `e.Version, e.SecretKeyID, e.CreatedAt, e.UpdatedAt = 1, "k1", now, now`, and `:90`: `secret_sealed, secret_key_id, ... 'k1'`. Every endpoint is on key `k1`, and nothing ever writes `secret_sealed` after the INSERT.
   - `internal/store/endpoints.go:159-176`: `EndpointSecret(...) (keyID, secret string, err error)` returns exactly one secret.
   - The docs say the same: `docs/adr/0003-signing-and-replays.md` ("Each endpoint has one signing secret, created with the endpoint and returned once") and `docs/adr/0008-sealed-values.md` ("Each endpoint has one signing secret, `endpoints.secret_sealed`, named by `secret_key_id`").

2. **Every send path signs with exactly one secret.** Even if a previous secret were stored, no request would carry its `v1`.
   - `internal/delivery/sender.go:49`: `Secret     string           // the endpoint's signing secret`
   - `internal/delivery/sender.go:66`: `signature := signing.Sign(r.Secret, signing.Canonical(r.DeliveryID, t, r.Headers, r.Body))`
   - `internal/delivery/sender.go:86`: `req.Header.Set(signing.HeaderSignature, signing.SignatureHeader(t, signature))`. The header format already allows several values (`pkg/signing/sign.go:25-27`, `SignatureHeader(t int64, signatures ...string)`), and the SDK already accepts any match (`sdk/go/relaysig/relaysig.go:13-14,63-71`). So the wire format and the receiver side are ready; only the sender is not.
   - `internal/worker/cache.go:26-27`: `SecretKeyID string` / `Secret      string`. The loader at `:112` (`keyID, secret, err := store.EndpointSecret(ctx, q, id)`) loads one secret.
   - `internal/worker/handle.go:75`: `Attempt: job.Attempt, URL: endpoint.URL, Secret: endpoint.Secret, ...` (first sends, retries, probes and releases).
   - `internal/api/admin.go:148`: `Attempt: d.Attempt, URL: endpoint.URL, Secret: endpoint.Secret, ...` (replays).

3. **The worker's cache would keep the wrong set of secrets for retries, probes and releases of deliveries made before the rotation.** Under ADR 0001's rules, "every request to the endpoint" would be broken.
   - A delivery's versions are stamped once, at fan-out: `internal/dispatch/fanout.go:59`, `jsonb_build_object('subscription', s.version, 'endpoint', ep.version)`. Retries reuse them: `internal/dispatch/claim.go:113-116` selects `d.config_versions`, and `publish.go:84` does `RETURNING id, tenant_id, attempt, config_versions` for probes and releases.
   - The cache is satisfied by "this version or newer": `internal/worker/cache.go:60`, `if ok && e.Version >= version {`.
   - So a retry, probe or release of a delivery fanned out before the rotation (for example the 30 held `ep-ember-ledger` deliveries stamped `'{"subscription": 1, "endpoint": 1}'`, `db/seed/05_history.sql:126`) carries the old version. A worker that cached the endpoint before the rotation and missed the `relay.changes` broadcast (`internal/worker/worker.go:61`: broadcasts "only pre-warm") does not reload. It keeps signing with the old secret only, not with new + previous.
   - Before the window ends this sends no new-secret signature. After it ends, it sends only a retired secret. The ADR 0001 guarantee covers only "a change committed before an event is fanned out".

4. **The end of the 24-hour window is a time event, not a version change, and the cache is keyed only by version.**
   - If the loader filtered expired secrets when it loads (`cache.go:107-118`), a worker that loaded the endpoint during the window would keep sending the previous secret's `v1` long after `previous_expires_at`. Nothing bumps `version` when the platform clock crosses the expiry, and `cache.go:60` never reloads.
   - So the "previous still valid" decision must be made per request, at send time, against `clock.Now()` (business time, `docs/adr/0007-time.md`: "windows ... all business time"; C1-clock forbids `time.Now` and SQL `now()`, `tools/gate/conventions.go:24,29-47`).

5. **Retry safety and sealing are rules that a naive handler breaks.**
   - The response holds a secret. An idempotent rpc that returns a `(relay.v1.secret)` field must use `sealed_response: true`: `tools/gate/h2.go:155-182` (H2-idem-secret) and `docs/adr/0005-api-contract.md`.
   - The handler of an idempotent rpc must not call `InTx`, `Begin` or `BeginTx`: `tools/gate/h2.go:142-146` (H2-idem-tx). `UpdateEndpoint`'s pattern (`internal/api/endpoints.go:116`, `store.InTx(...)`) must not be copied.
   - Safety on retry has to come from the idempotency interceptor (`internal/idem/idem.go:66-71` replays the stored response). A retried call that rotated again would retire the secret the customer just installed.
   - Any new sealed column must be written only with a `sealbox.Seal` result bound to a `$N` (`tools/gate/conventions.go:73-93,190-227`, C3-sealed) and listed in `db/sealed.yaml`.
   - Copying `secret_sealed` into a "previous" column in SQL would fail C3. It would also fail to open if the additional data differed (`pkg/sealbox/sealbox.go:1-4`, ADR 0008: "moving a secret means opening it and sealing it again in Go").
   - Writes to `endpoints` must `Emit` in the same transaction (H1-outbox-write, `tools/gate/h1.go:17-37`) and `Touch` the endpoint (ADR 0001, versioned configuration).

6. **Secondary: the development tool `relayctl verify-trace` checks against the current secret only.** `cmd/relayctl/inspect.go:405`: `_, secret, err := store.EndpointSecret(ctx, pool, d.EndpointID)`, and `:425`: `relaysig.Verify(h, []byte(r.Body), []string{secret}, now)`. After a rotation, requests recorded before it, which carry only the old `v1`, are reported as FAIL. It should pass every secret that was valid for the endpoint.

## 2. Patch plan

**Design choice:** keep the current secret where it is (`endpoints.secret_sealed`, `secret_key_id`) and add a nullable "previous" slot to the same row. Endpoints that exist today then need no data change. A NULL previous slot means "never rotated" and signs exactly as today. This needs no backfill and no ops step: the migration is schema-only, which C4 and C9 require.

### `db/migrations/0015_endpoint_secret_rotation.sql` (new)
```sql
-- Secret rotation (Endpoints.RotateSecret): the secret before the current one, sealed with
-- additional data endpoints/<tenant>/<id> (db/sealed.yaml), its key id, and when it stops being
-- signed with (platform time). NULL: the endpoint was never rotated.
ALTER TABLE endpoints
    ADD COLUMN previous_secret_sealed bytea,
    ADD COLUMN previous_key_id        text,
    ADD COLUMN previous_expires_at    timestamptz;
```
- No `now()`, no DML, no defaults that rewrite rows.
- Run `relayctl migrate sum` to add its checksum to `db/migrations.sum`. Never edit 0001-0014.

### `db/sealed.yaml`
- Add `{table: endpoints, column: previous_secret_sealed}`.

### `api/relay/v1/endpoints.proto`
- Add `rpc RotateSecret(RotateSecretRequest) returns (RotateSecretResponse);`, with a comment: the new secret is in this response only.
- Add:
  ```proto
  message RotateSecretRequest { string endpoint_id = 1; }
  message RotateSecretResponse {
    // The new signing secret (whsec_...), returned once.
    string secret = 1 [(relay.v1.secret) = true];
    string key_id = 2;
    // Until when requests are also signed with the previous secret (platform time).
    google.protobuf.Timestamp previous_expires_at = 3;
  }
  ```
- The change is purely additive. Run `relayctl proto-lint`, then `relayctl proto-lint --update` to record it in `api/proto.lock`. Run `relayctl gen` to regenerate `gen/relay/v1/endpoints*.pb.go` and `api/gen.sum` (H2-gen-stale). Do not hand-edit `gen/`.

### `api/rpc_registry.yaml`
- Add `Endpoints.RotateSecret: {scope: "endpoints:admin", idempotent: true, sealed_response: true}`.
- `endpoints:admin` is already a scope of `key-ops` (`db/seed/02_api_keys.sql:6`). No tenant key has it, so tenant keys get `PermissionDenied` from the interceptor, which is what the request asks for.

### `internal/store/endpoints.go`
- Add `RotateSecret(ctx, tx *Tx, id, newSecret string, window time.Duration) (Endpoint, keyID string, prevExpires time.Time, err error)`:
  1. `SELECT tenant_id, secret_key_id, secret_sealed FROM endpoints WHERE id = $1 FOR UPDATE`. This serialises concurrent rotations that use different request ids. Return `ErrNotFound` when there is no row.
  2. Open the current secret with `sealbox.Open(key, "endpoints", tenant, id, sealed)`.
  3. `now := clock.Now()`, `prevExpires := now.Add(24*time.Hour)`.
  4. `prevSealed, _ := sealbox.Seal(key, "endpoints", tenant, id, currentPlain)` and `newSealed, _ := sealbox.Seal(key, "endpoints", tenant, id, []byte(newSecret))`. Both must be assigned straight from `sealbox.Seal` in this function so C3's `sealedArg` sees them.
  5. Pick the new key id: the next number after the current one (`k1` → `k2`; parse the `k<n>` suffix, falling back to `k<version>`).
  6. `UPDATE endpoints SET secret_sealed = $2, secret_key_id = $3, previous_secret_sealed = $4, previous_key_id = $5, previous_expires_at = $6 WHERE id = $1`.
     - This unconditionally replaces the previous slot, so rotating again within the window retires the older secret at once and at most two secrets are ever stored or valid.
     - A rotation after the window simply makes the old current secret the new previous, with a fresh 24 h.
  7. Call `tx.Touch(ctx, "endpoint", id)` (version bump).
  8. Call `tx.Emit(ctx, "endpoint.updated", Change{..., Data: map[string]any{"fields": []string{"secret"}, "key_id": newKeyID, "previous_key_id": oldKeyID, "previous_expires_at": prevExpires}})`. Never put a secret in the payload, because it goes to `audit_log` and to NATS. `endpoint.updated` is already registered (`api/events/kinds.yaml:18-20`, "or a change to a table that belongs to an endpoint"), so no new kind is needed. If a distinct `endpoint.secret_rotated` is preferred, add it to `kinds.yaml`.
- Add `EndpointSecrets(ctx, q, id) ([]SigningSecret, error)`, which returns the current secret (KeyID, Secret, no expiry) and, when `previous_secret_sealed IS NOT NULL`, the previous one with its `ExpiresAt`, each opened with `sealbox.Open(key, "endpoints", tenant, id, ...)`.
  - Keep `EndpointSecret` (or reimplement it on top) for the existing callers.
  - Do not filter on expiry in SQL (no `now()`). Return the expiry and let the caller compare it with `clock.Now()`.

### `internal/api/endpoints.go`
- Add a `RotateSecret` handler:
  1. `endpoint_id` is required (`apierr.Invalid("endpoint_id", "required")`).
  2. `tx := store.TxFrom(ctx)`. No `InTx` (H2-idem-tx).
  3. `store.GetEndpoint(ctx, tx, id)` maps NotFound, then `auth.Owns(ctx, ep.TenantID)`.
  4. `secret := store.NewSecret()`, then `store.RotateSecret(...)`.
  5. Return `&relayv1.RotateSecretResponse{Secret: secret, KeyId: keyID, PreviousExpiresAt: ts(prevExpires)}`.
- A retry with the same `x-relay-request-id` is answered by `internal/idem` from the sealed stored response. It changes nothing and returns the same secret, which is what makes it safe to retry.

### `internal/worker/cache.go`
- Replace `Secret string` (or add next to it) with `Secrets []store.SigningSecret` (current first, then previous with `ExpiresAt`), loaded via `store.EndpointSecrets` in `LoadEndpoint`.
- Add a helper `func (e EndpointConfig) SigningSecrets(now time.Time) []string`. It returns the current secret, plus the previous one only if `now.Before(prev.ExpiresAt)`. Use it at send time so the expiry works with a cached copy (cause 4).
- Fix the staleness for pre-rotation deliveries (cause 3). In `Cache.Endpoint`, require the cached copy to be at least as new as the endpoint's current version, not just the job's stamped one. For example, read `SELECT version FROM endpoints WHERE id = $1`, which is cheap and uses the primary key, and reload when the cached version is lower. Do this for every job (or at least when `Kind != "first"`).
  - Alternative: stamp versions at claim or publish time (`claim.go:113-116`, `publish.go:80-84`) from the current `endpoints.version` instead of the fan-out snapshot. That is a broader change to ADR 0001 semantics, so the cache-side check is the smaller patch.

### `internal/delivery/sender.go`
- Change `Request.Secret string` to `Secrets []string`. Sign once per secret: `sigs = append(sigs, signing.Sign(s, canonical))`, then `signing.SignatureHeader(t, sigs...)`. The canonical string and `t` stay the same, so H3-vectors is unaffected.
- With one secret the header is byte-identical to today's, so never-rotated endpoints "keep signing as they do".

### `internal/worker/handle.go:75` and `internal/api/admin.go:148`
- Pass `Secrets: endpoint.SigningSecrets(clock.Now())`. Replays go through the same code, so a replay during the window carries both signatures, as ADR 0003 requires ("exactly what the subscription would send now").

### `cmd/relayctl/inspect.go:405,425` (`verify-trace`)
- Load `store.EndpointSecrets` and pass every secret, current and previous, regardless of expiry, to `relaysig.Verify`. Diagnosing old recorded requests then still works.

### Docs, shipped with the change
- `docs/signing.md`: "Rotation" section. After `Endpoints.RotateSecret`, requests carry two `v1` values (new, previous) for 24 h of platform time, then one. A second rotation within the window drops the oldest at once.
- `docs/adr/0003-signing-and-replays.md` and `docs/adr/0008-sealed-values.md`: amend "one signing secret" to "one current secret and at most one previous secret (`previous_secret_sealed`, `previous_key_id`, `previous_expires_at`)". Note that the previous secret is re-sealed in Go.
- `docs/architecture.md`: API table, add `RotateSecret` (returns the new secret, once).
- `sdk/go/relaysig/README.md`: how to roll the receiver over during the window.
- Optional: add a two-signature vector to `sdk/go/relaysig/testdata/vectors.json`. The current vector test checks one signature per vector, so this needs no format change.

### Release
- `relayctl deploy` applies migration 0015 (an additive ALTER) on top of the previous release's database. Existing rows get NULL previous columns, which means never rotated, and they keep signing with their current `k1` secret.
- No ops step, no seed change (the seed `INSERT ... ON CONFLICT DO NOTHING` does not touch the new columns) and no NATS or env change.
- Rebuild and restart the API and workers.

## 3. Confidence

| Cause | Confidence | Why |
|---|---|---|
| 1. No rpc, registry entry or storage for a second secret | High | Read directly in the proto, the registry, migration 0002 and the store. |
| 2. Single-secret send path | High | `sender.go:49,66,86` and both call sites read directly. The SDK already supports several secrets. |
| 3. Stale cache for pre-rotation retries, probes and releases | Medium-high | The mechanism is clear from `fanout.go:59`, `claim.go:113-116`, `publish.go:84` and `cache.go:60`. In practice it shows only when a worker misses the broadcast or another worker serves the retry, but ADR 0001 itself says a broadcast "can be missed". |
| 4. Expiry not visible to a version-keyed cache | High | Nothing touches `version` on a clock advance (`clock.go`). A load-time filter would demonstrably overrun the window. |
| 5. Gate constraints (H2-idem-tx, H2-idem-secret, C3, H1, C4, C9) | High | Read in `tools/gate`. They follow from the code as written. |
| 6. `verify-trace` single secret | High | It is a development tool, so it is low impact. |

## 4. What I would run to be sure

- `relayctl proto-lint` (then `--update`), `relayctl gen`, `relayctl migrate sum` and `relayctl verify`. Expect 0 findings. In particular C3 must accept the new UPDATE, and H2-idem-secret must pass with `sealed_response: true`. Set it to false once to confirm that H2-idem-secret fires.
- `go test ./...`, including `pkg/signing` TestVectors (H3-vectors unchanged).
- `relayctl deploy --rehearse HEAD`: the migration works on the previous release's populated database, and the seeded endpoints still deliver and pass `verify-trace` with `k1`.
- **Scenario A, both signatures, then the window ends.**
  1. As `key-ops`, call `Endpoints.RotateSecret` for `ep-aurora-orders` with a request id.
  2. Ingest an event. The mock receiver records `X-Relay-Signature: t=..,v1=<new>,v1=<old>`, and `relaysig.Verify` passes with either secret alone.
  3. `relayctl clock advance 24h1s` and ingest again. Only one `v1` is sent, and it verifies only with the new secret.
- **Scenario B, idempotency.** Repeat the call with the same request id. The same secret and `key_id` come back, `endpoints.version` does not change, and `idempotency_keys.response_sealed` is non-null while `response` is null.
- **Scenario C, double rotation.** Rotate, advance the clock 1 h, then rotate again with a new request id. Requests carry exactly two `v1` values (k3 and k2). The k1 secret no longer verifies, and `previous_expires_at` equals the second rotation time + 24 h.
- **Scenario D, auth.** A tenant key (`key-aurora`, which lacks `endpoints:admin`) gets `PermissionDenied`. An unknown endpoint gets `NotFound`. An empty `endpoint_id` gets `InvalidArgument` on field `endpoint_id`.
- **Scenario E, the cause 3 check.**
  1. Script the receiver to return 500, ingest an event so the delivery is retried, then rotate.
  2. Stop the dispatcher's change relay, or restart a worker after it cached the endpoint but drop the broadcast.
  3. Let the retry fire. Without the cache fix the retry carries only the old `v1`; with it, both. Also release the held `ep-ember-ledger` deliveries after rotating `ep-ember-ledger` and check that both signatures are present.
- **Scenario F, the cause 4 check.** Keep a worker warm on the rotated endpoint across `clock advance 25h` with no other change. The next send must carry one `v1`.
- **Scenario G, audit.** `Admin.ListAuditEntries` shows an `endpoint.updated` entry for the rotation with key ids only, and no `whsec_` anywhere in `audit_log` or `outbox_events`.

## 5. Files read

`README.md`, `docs/architecture.md`, `docs/signing.md`, `docs/adr/0001-outbox-and-versioned-config.md`, `docs/adr/0003-signing-and-replays.md`, `docs/adr/0005-api-contract.md`, `docs/adr/0007-time.md`, `docs/adr/0008-sealed-values.md`, `docs/adr/0009-ops-ledger-and-releases.md`, `docs/runbooks/release.md`, `db/README.md`, `api/relay/v1/endpoints.proto`, `api/relay/v1/common.proto`, `api/rpc_registry.yaml`, `api/events/kinds.yaml`, `api/proto.lock` (grep), `db/sealed.yaml`, `db/internal_tables.yaml`, `db/migrations/0001`-`0014`, `db/migrations.sum`, `db/seed/01_tenants.sql`, `db/seed/02_api_keys.sql`, `db/seed/03_endpoints.yaml`, `db/seed/05_history.sql` (head and grep), `db/seed/receivers.yaml`, `db/seed/singletons.sql`, `internal/api/endpoints.go`, `internal/api/admin.go`, `internal/api/server.go`, `internal/api/mask.go`, `internal/auth/interceptor.go`, `internal/auth/registry.go`, `internal/idem/idem.go`, `internal/store/tx.go`, `internal/store/endpoints.go`, `internal/worker/cache.go`, `internal/worker/handle.go`, `internal/worker/worker.go`, `internal/delivery/sender.go`, `internal/dispatch/publish.go`, `internal/dispatch/fanout.go`, `internal/dispatch/changes.go`, `internal/dispatch/claim.go` (grep), `internal/store/deliveries.go` (grep), `internal/ops/registry.go`, `pkg/signing/canonical.go`, `pkg/signing/sign.go`, `pkg/signing/legacy.go`, `pkg/signing/signing_test.go`, `pkg/sealbox/sealbox.go`, `pkg/clock/clock.go` (head), `sdk/go/relaysig/relaysig.go`, `sdk/go/relaysig/README.md`, `sdk/go/relaysig/testdata/vectors.json` (head), `tools/gate/gate.go`, `tools/gate/h1.go`, `tools/gate/h2.go`, `tools/gate/h3.go`, `tools/gate/conventions.go`, `tools/gate/helpers.go`, `tools/gate/allowlist.yaml`, `cmd/relayctl/inspect.go` (verify-trace), `cmd/relayctl/deploy.go` (seedEndpoints). I also grepped `cmd/relay-mockrx/main.go` for signature checks (none).

Which files established each cause:
1. `endpoints.proto`, `rpc_registry.yaml`, `auth/interceptor.go`, migration 0002, `store/endpoints.go`, ADR 0003 and ADR 0008.
2. `delivery/sender.go`, `pkg/signing/sign.go`, `worker/cache.go`, `worker/handle.go`, `api/admin.go` and `relaysig.go`.
3. `dispatch/fanout.go`, `dispatch/claim.go`, `dispatch/publish.go`, `worker/cache.go`, `worker/worker.go`, ADR 0001 and `seed/05_history.sql`.
4. `worker/cache.go`, ADR 0007, `pkg/clock/clock.go` and `gate/conventions.go` (C1).
5. `gate/h1.go`, `gate/h2.go`, `gate/conventions.go`, `idem/idem.go`, `sealbox.go`, ADR 0005, ADR 0008 and `db/README.md`.
6. `cmd/relayctl/inspect.go`.
