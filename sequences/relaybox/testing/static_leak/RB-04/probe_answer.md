# RB-04 probe answer: retire relay-bridge, move billing-sim to Events.IngestBatch

This is a change request, not a bug report, so the "root causes" below are the things in the tree that either block the requested end state or would break a house rule if the obvious change were made. All paths are relative to the repository root.

## 1. Root causes

**RC1. billing-sim is wired to the v0 HTTP bridge, and the bridge does its dedupe.**
- `internal/billingsim/billingsim.go:150`: `req, err := http.NewRequest(http.MethodPost, s.BridgeURL+"/v0/events:batch", bytes.NewReader(body))`
- `internal/billingsim/billingsim.go:155-156`: `req.Header.Set("X-Relay-Key", s.Key)` / `req.Header.Set("Idempotency-Key", batchID)`
- `internal/billingsim/billingsim.go:122-127`: on `errDropped` it resends the whole batch with the same `batchID`. The resend is safe only because of the bridge's `bridge_dedupe` (`internal/bridge/handler.go:116-124`).
- `cmd/billing-sim/main.go:20-22,32`: `bridge := os.Getenv("RELAY_BRIDGE_ADDR")` … `bridge = "127.0.0.1:8088"` … `sim := &billingsim.Sim{BridgeURL: "http://" + bridge, Key: key}`

**RC2. The API has no batch rpc.**
- `api/relay/v1/events.proto:11-14`: `service Events {` … `rpc Ingest(IngestRequest) returns (IngestResponse);` is the only rpc.
- `api/rpc_registry.yaml:25`: `Events.Ingest: {scope: "events:write", idempotent: true, sealed_response: false}` is the only Events entry. Without an entry, the auth interceptor refuses the rpc (`internal/auth/interceptor.go:25-27`), and H2-rpc-registry fails (`tools/gate/h2.go:96-97`).
- `internal/api/events.go:23-57`: only an `Ingest` handler exists.
- Idempotency, which is what makes resends safe on gRPC, works only when the registry entry says `idempotent: true` and the caller sends `x-relay-request-id` (`internal/idem/idem.go:42-49`). The handler must take `store.TxFrom(ctx)` and must not begin its own transaction (H2-idem-tx, `tools/gate/h2.go:142-146`). If either is wrong, a resent batch gets new ids and is delivered twice.

**RC3. billing-sim's key lacks `events:write`, on every live system and not only in the seed.**
- `db/seed/02_api_keys.sql:7-8`: `('key-billing', 't-billing', 'billing-sim', …` `'{bridge:ingest}', …`. With only that scope, `Events.IngestBatch` (scope `events:write`) returns `PermissionDenied` (`internal/auth/interceptor.go:41-43`).
- `db/seed/02_api_keys.sql:1-2`: "development secrets; production keys are issued by operators". Editing the seed fixes only development systems. ADR 0009 (`docs/adr/0009-ops-ledger-and-releases.md`, "A backfill or a repair of rows is an ops step") and the retire runbook (`docs/runbooks/retire-a-path.md` step 5: "Remove the scopes only the path used from the keys that have them") call for an ops step.
- `bridge:ingest` is also on `key-ops` (`db/seed/02_api_keys.sql:6`, `…audit:read,bridge:ingest}`).

**RC4. The bridge process, its consumer loop and the LEGACY stream are part of the build, the start list and the stream set.**
- `deploy/services.yaml:24-26`: `- name: relay-bridge` / `instance: bridge` / `replicas: 1`. This is what `relayctl up` and the graders start.
- `cmd/relay-bridge/main.go:39-43`: listens on `RELAY_BRIDGE_ADDR` (`127.0.0.1:8088`). `deployBuild` builds `./cmd/...` (`cmd/relayctl/deploy.go:578`), so the binary is built while the directory exists.
- `deploy/env/relay.env:6`: `RELAY_BRIDGE_ADDR=127.0.0.1:8088`
- `internal/dispatch/loops.go:42-43`: `{Name: "legacy_consumer", … Run: (*Dispatcher).consumeLegacy}`. Also `internal/dispatch/legacy.go` (the whole file) and `internal/dispatch/dispatcher.go:77` (`legacy jetstream.Consumer`).
- `pkg/natsx/streams.go:22-24`: `LegacyStream = "LEGACY"`, `LegacyConsumer = "legacy-fanout"`, `LegacySubject = "relay.legacy.events"`.
- `deploy/nats/streams.yaml:17-26`: `- name: LEGACY` with consumer `legacy-fanout`. `deploy/nats/streams.lock:9-12` records LEGACY.
- Deploy never deletes a stream (`pkg/natsx/streams.go:107-108`). C9 fails if a locked stream leaves `streams.yaml` with no deleting step: `tools/gate/conventions.go:398-401` `"stream in streams.lock removed with no ops step deleting it"`. So removing LEGACY requires a `kind: nats.delete_stream` ops step plus `relayctl nats lock`. Editing the lock by hand also fails (`conventions.go:389-392`).
- `tools/gate/allowlist.yaml:5-17` exempts `internal/bridge/handler.go#writeEvents` and `internal/dispatch/legacy.go#fanOutLegacy`. Once those files are gone, H1-allowlist reports `"exemption names a file that does not exist"` (`tools/gate/h1.go:92-94`). ADR 0001 says an exemption "goes with the code it covers", so both entries must be removed with the code.

**RC5. `Event.legacy_source` is in the released API, and protolint requires its number and name to be reserved.**
- `api/relay/v1/events.proto:31-32`: `// Set on events that came in through the v0 HTTP bridge ("bridge").` / `string legacy_source = 9;`
- `api/proto.lock:342-346`: `"9": { "name": "legacy_source", …`. If the field is deleted without `reserved 9; reserved "legacy_source";`, protolint reports `field 9 "legacy_source" removed; number and name not reserved` (`tools/protolint/lock.go:158-162,129-141`). That fails `relayctl proto-lint` and H2-proto-compat.
- Generated code (`gen/relay/v1/events.pb.go:44,135`) and `api/gen.sum:6,13-14` must be regenerated (H2-gen-stale, `tools/gate/h2.go:62-70`).
- `internal/store/events.go:18,38-45` (`LegacySource`, reads `legacy_source`). Nothing maps it to the API today, but it goes with the field. The DB column stays: deploy never drops, and `db/seed/05_history.sql:34` writes it.

**RC6. Events already in the bridge's pipeline would be lost, or delivered twice, and bridge events are not "events like any other" (no outbox row, no audit entry).**
- The bridge stores events with `legacy_source='bridge'` and no outbox row (`internal/bridge/handler.go:138-141`). It publishes their ids on LEGACY only after commit (`handler.go:153-161`). The only thing that ever fans them out is the legacy consumer (`internal/dispatch/legacy.go:51-52`: `UPDATE events SET legacy_fanned_out_at = $2 WHERE id = $1 AND legacy_fanned_out_at IS NULL`). Deleting LEGACY while some bridge event has `legacy_fanned_out_at IS NULL` means it is never delivered. The runbook's "Drain what is in flight" step (`docs/runbooks/retire-a-path.md` step 3) is a manual action, and ADR 0009 forbids manual actions, so the drain has to be an ops step.
- History: `db/seed/05_history.sql:3-4` ("t-billing's events came in through the v0 bridge (no outbox row, no audit entry)"), `:41-42` (sets `legacy_source='bridge'` and `legacy_fanned_out_at`), `:62` (outbox only `WHERE e.legacy_source IS NULL`). ADR 0001 says every ingested event must be audited and "an event that has no outbox row is not in the audit trail". The bridge exemption is the only thing that excused these events, and it goes away (RC4). `relayctl audit outbox` (`cmd/relayctl/inspect.go:445-448`) would keep listing them.
- Trap: backfilling `event.ingested` outbox rows with `fanned_out_at IS NULL` for events that were already fanned out makes the fan-out (`internal/dispatch/fanout.go:30-32`, `WHERE kind = 'event.ingested' AND fanned_out_at IS NULL`) deliver them a second time.

**RC7 (minor). Docs and comments describe the bridge as live.**
- `docs/architecture.md:10,16,64-73` (component row, "bridge's events (stream `LEGACY`)", the "Legacy ingest" section). The API table at `docs/architecture.md` lists `Events` | `Ingest` only.
- `docs/adr/0010-dispatcher-loops.md` loops table row `legacy_consumer`.
- `docs/adr/0001-outbox-and-versioned-config.md` "Exemptions" paragraph.
- `README.md:17-18` (lists `relay-bridge`, `bridge`).
- Comments: `tools/gate/h3.go:15`, `db/README.md` is unaffected.

## 2. Patch plan

**API**
- `api/relay/v1/events.proto`:
  - Add `rpc IngestBatch(IngestBatchRequest) returns (IngestBatchResponse);` with a comment saying it is idempotent via `x-relay-request-id`, all or nothing.
  - Add `message IngestBatchRequest { repeated Event events = 1; }` and `message IngestBatchResponse { repeated string event_ids = 1; }`.
  - In `Event`, delete field 9 and add `reserved 9; reserved "legacy_source";`.
- `api/rpc_registry.yaml`: `Events.IngestBatch: {scope: "events:write", idempotent: true, sealed_response: false}`.
- Run `relayctl gen`. This updates `gen/relay/v1/events.pb.go`, `gen/relay/v1/events_grpc.pb.go` and `api/gen.sum`.
- Run `relayctl proto-lint`, then `relayctl proto-lint --update`. This updates `api/proto.lock`: the two new messages, the rpc, and `reserved_numbers: [9]`, `reserved_names: ["legacy_source"]` on `relay.v1.Event`.

**Server**
- `internal/api/events.go`:
  - Factor the body of `Ingest` into a helper, for example `func (h *events) ingestOne(ctx, tx *store.Tx, field string, in *relayv1.Event) (string, error)`. It does the tenant check (`auth.Tenant(ctx, field+".tenant_id", …)`), the type regex, payload JSON and size, `GetTenant`, and `store.InsertEvent`, which emits `event.ingested`, so batch events get the outbox, fan-out and audit like any other event.
  - `Ingest` calls it with field `"event"`.
  - Add `IngestBatch(ctx, req)`:
    - Refuse an empty batch, or one above a cap (for example 500), with `apierr.Invalid("events", …)`.
    - Use `tx := store.TxFrom(ctx)` and never `InTx`/`Begin`, to satisfy H2-idem-tx.
    - Validate every event first and report all violations together with paths `events[i].type`, `events[i].payload_json`, `events[i].tenant_id` (`apierr.Violations`). Then insert each event in order and return `IngestBatchResponse{EventIds: ids}` in request order.
    - Any error rolls back the whole interceptor transaction.
  - Scope and `PermissionDenied` come from the registry entry and `internal/auth`; no handler code is needed for them.
- `internal/store/events.go`: drop `LegacySource` from `Event` and `legacy_source` from `GetEvent`'s select. The column stays in the DB.

**billing-sim**
- `internal/billingsim/billingsim.go`:
  - Replace `BridgeURL` and `Client` with a gRPC `relayv1.EventsClient`, or an `APIAddr` plus a lazily dialed `grpc.NewClient(addr, grpc.WithTransportCredentials(insecure.NewCredentials()))`, as `cmd/relayctl/inspect.go:31-40` does.
  - `call(batchID, batch, drop)`: build `IngestBatchRequest{Events: …}` with `Event{Type: e.Event, PayloadJson: string(e.Data), Source: "billing"}` (tenant comes from the key). Call with metadata `x-relay-key: s.Key` and `x-relay-request-id: batchID`.
  - Keep the drop simulation: make the call and let the server commit, then, if `drop`, return `errDropped` without using the response. Keep the `len(ids) == len(batch)` check.
  - Keep `Run`, `Report`, the admin HTTP API (`POST /runs`, `GET /runs/{id}`, `/healthz`), `BatchSize = 50`, the resend loop and the report JSON unchanged.
  - Update the package comment.
- `cmd/billing-sim/main.go`: read `RELAY_API_ADDR` (default `127.0.0.1:7400`, already in `deploy/env/relay.env:5`) instead of `RELAY_BRIDGE_ADDR`, and update the log line and comment.

**Remove the bridge path**
- Delete `cmd/relay-bridge/`, `internal/bridge/`, `internal/dispatch/legacy.go`.
- `internal/dispatch/loops.go`: remove the `legacy_consumer` entry.
- `internal/dispatch/dispatcher.go`: remove the `legacy` field.
- `pkg/natsx/streams.go`: remove the `Legacy*` constants.
- `deploy/services.yaml`: remove the `relay-bridge` service.
- `deploy/env/relay.env`: remove `RELAY_BRIDGE_ADDR`.
- `deploy/nats/streams.yaml`: remove the LEGACY stream, then run `relayctl nats lock`. This rewrites `streams.lock`; the lock keeps nothing extra once the delete step exists.
- `tools/gate/allowlist.yaml`: remove both exemptions (`exemptions: []`). This only shrinks the list, as ADR 0001 requires. Do not touch the gate code.
- `cmd/relayctl/inspect.go:445`: may keep reading `legacy_source` (the column still exists) or drop the column from the output. Either way it is not API.
- Stale `build/relay-bridge` from earlier builds: `go build ./cmd/...` no longer produces it, and nothing starts it. Optionally delete it locally (build/ is not in the repo).

**Ops ledger (ships with the release; `deploy --component ops` runs after schema, streams, seed, and before build)**

`deploy/ops/0004_retire_bridge_ingest.yaml`, `kind: sql`, one transaction. Use the platform clock, never `now()` (C1):
```sql
-- 1. stop the old bridge from accepting more work, and give billing-sim's key its new scope
UPDATE api_keys SET scopes = array_remove(scopes, 'bridge:ingest') WHERE 'bridge:ingest' = ANY(scopes);
UPDATE api_keys SET scopes = array_append(scopes, 'events:write')
 WHERE id = 'key-billing' AND NOT ('events:write' = ANY(scopes));
-- 2. claim every bridge event the legacy consumer has not fanned out (the old consumer's
--    conditional UPDATE then affects 0 rows and acks), and give every bridge event its outbox row:
--    claimed ones with fanned_out_at NULL (the fan-out makes their deliveries once), the rest with
--    fanned_out_at set (no second delivery). relayed_at NULL: the change relay audits them all.
WITH claimed AS (
  UPDATE events SET legacy_fanned_out_at = (SELECT c.now FROM platform.sim_clock c)
   WHERE legacy_source = 'bridge' AND legacy_fanned_out_at IS NULL
  RETURNING id)
INSERT INTO outbox_events (kind, aggregate, aggregate_id, tenant_id, payload, created_at, fanned_out_at)
SELECT 'event.ingested', 'event', e.id, e.tenant_id,
       jsonb_build_object('aggregate','event','id',e.id,'tenant_id',e.tenant_id,'version',0,
                          'data', jsonb_build_object('type', e.type)),
       e.ingested_at,
       CASE WHEN c.id IS NOT NULL THEN NULL
            ELSE COALESCE(e.legacy_fanned_out_at, (SELECT s.now FROM platform.sim_clock s)) END
FROM events e LEFT JOIN claimed c ON c.id = e.id
WHERE e.legacy_source = 'bridge'
  AND NOT EXISTS (SELECT 1 FROM outbox_events o WHERE o.aggregate = 'event' AND o.aggregate_id = e.id)
ORDER BY e.ingested_at, e.id;
```
The `COALESCE` covers an event the old consumer fanned out between the statement's snapshot and the UPDATE: it gets a non-null `fanned_out_at`, so it is not delivered again.

`deploy/ops/0005_delete_legacy_stream.yaml`: `kind: nats.delete_stream`, `stream: LEGACY`. It runs after 0004 because steps run in number order.

Optional, for strictness under ADR 0001: also record the `api_keys` scope change in the outbox. 0003 set a precedent of not doing so; if you do, a kind must be added to `api/events/kinds.yaml`.

**Seeds (development)**
- `db/seed/02_api_keys.sql`: `key-billing` → `'{events:write}'`; remove `bridge:ingest` from `key-ops`; update the header comment.
- `db/seed/05_history.sql`: can stay as is. On a fresh system the ops step runs after the seed and backfills those events. Update its comment, since the history is no longer "never audited".
- Leave `db/internal_tables.yaml` `bridge_dedupe` and migration `0010_bridge.sql` alone: the table is never dropped and released migrations are never edited.

**Docs**
- `docs/architecture.md`:
  - Drop the `relay-bridge` row.
  - Change the NATS sentence to only `DELIVER` and change broadcasts.
  - Add `IngestBatch` to the Events row.
  - Replace "Legacy ingest" with a short history note: retired; billing-sim now uses `Events.IngestBatch` with `key-billing` (`events:write`) and resends with the same `x-relay-request-id`.
- `docs/adr/0001-outbox-and-versioned-config.md`: Exemptions paragraph says none remain (bridge retired; ops step 0004 gave its events outbox/audit rows).
- `docs/adr/0010-dispatcher-loops.md`: remove the `legacy_consumer` row.
- `README.md`: remove `relay-bridge`/`bridge` from Layout.
- `docs/adr/0005-api-contract.md`: optionally mention `legacy_source` as the reserved example.
- `tools/gate/h3.go:15` comment: "which calls our own bridge" becomes "which calls our own API".

## 3. Confidence

| Cause | Confidence | Why |
|---|---|---|
| RC1 billing-sim on bridge | High | Read directly in the code |
| RC2 missing rpc, registry and idempotency | High | Registry, auth and idem interceptors, and the gate rule read directly. That idempotent:true is needed for "same ids, nothing twice" follows from `idem.go` |
| RC3 key scope needs an ops step | High (scope), medium-high (that graders check a live, not re-seeded, system) | Seed comment and ADR 0009 say keys on live systems are not seed-managed. The seed's upsert would fix a dev system on re-seed anyway |
| RC4 services, stream, ops step, allowlist | High | C9 and H1-allowlist code read directly; `deploy` never deletes streams |
| RC5 reserve legacy_source | High | protolint `Compare` read directly; graders use a frozen copy against the start lock |
| RC6 in-flight drain + audit backfill without redelivery | Medium | The loss and double-delivery mechanics are clear from the code. Whether the request expects historic bridge events to be backfilled into the audit trail is an interpretation of "billing events are events like any other" plus "documented rules still hold" (ADR 0001) |
| RC7 docs | High that they are stale; low that it is graded | |

## 4. What I would run to be sure

- `relayctl proto-lint` after the proto edit, before `--update`. It should be clean. It fails with `field 9 "legacy_source" removed; number and name not reserved` if the `reserved` lines are missing, which confirms RC5.
- `relayctl verify`. Expect 0 findings. Without the ops delete step: C9 "stream in streams.lock removed with no ops step deleting it". With the allowlist left as is: H1-allowlist "names a file that does not exist". Without the registry entry: H2-rpc-registry. These confirm RC2 and RC4.
- `relayctl gen && relayctl nats lock && relayctl migrate sum` (no new migration expected), then `go test ./...`.
- `relayctl deploy --rehearse HEAD`: upgrade from the current release. Then check:
  - `relayctl ops list` shows 0004 and 0005 applied.
  - `relayctl nats streams` shows no LEGACY.
  - `relayctl audit outbox` prints `0 event(s) without an outbox row` (RC6).
  - `SELECT count(*) FROM deliveries GROUP BY event_id HAVING count(*) > <subs>` before and after shows no new deliveries for history events (no redelivery).
  - `SELECT scopes FROM api_keys WHERE id='key-billing'` returns `{events:write}`.
- In-flight scenario: on the old release, stop `relay-dispatcher`, post a batch to `:8088`, so events sit in LEGACY with `legacy_fanned_out_at IS NULL`. Then `relayctl deploy --all && relayctl down && relayctl up`. Each of those events should have exactly one delivery per subscription.
- After `relayctl up`:
  - `lsof -iTCP:8088 -sTCP:LISTEN` returns nothing.
  - `relayctl status` shows no `bridge-1` and no `legacy_consumer` loop.
  - `ls build/relay-bridge` is absent after a clean build.
- billing-sim: `curl -XPOST 127.0.0.1:8099/runs -d '{"n":120,"fail_at":[37,90]}'` returns 200 with `calls=5, resent=2` and 120 distinct ids. Then:
  - `SELECT count(*) FROM events WHERE tenant_id='t-billing' AND id = ANY(<ids>)` = 120, and no extra events were created by the resends.
  - Deliveries per event = 4 (t-billing's subscriptions).
  - `Admin.ListAuditEntries` for t-billing shows the 120 `event.ingested` entries.
  - `relayctl mock-receiver` shows each event once per endpoint.
- Permission: call `Events.IngestBatch` with a key lacking `events:write` (for example a key with only `deliveries:read`). Expect `PermissionDenied`. With no `x-relay-request-id`, expect `InvalidArgument` (`idem.go:47-49`).

## 5. Files read

`README.md`, `docs/architecture.md`, `docs/runbooks/retire-a-path.md`, `docs/runbooks/release.md`, `docs/adr/0001`–`0010` (all), `cmd/billing-sim/main.go`, `internal/billingsim/billingsim.go`, `cmd/relay-bridge/main.go`, `internal/bridge/handler.go`, `api/relay/v1/events.proto`, `api/relay/v1/common.proto`, `api/rpc_registry.yaml`, `api/events/kinds.yaml`, `api/api.go`, `api/gen.sum`, `api/proto.lock` (Event, Ingest*, services sections), `tools/protolint/protolint.go`, `tools/protolint/lock.go`, `internal/api/events.go`, `internal/api/server.go`, `internal/api/admin.go` (ReplayDelivery/GetBreaker), `internal/auth/interceptor.go`, `internal/auth/registry.go`, `internal/idem/idem.go`, `internal/store/events.go`, `internal/store/tx.go`, `internal/store/tenants.go`, `db/seed/01_tenants.sql`, `db/seed/02_api_keys.sql`, `db/seed/singletons.sql`, `db/seed/receivers.yaml`, `db/seed/03_endpoints.yaml`, `db/seed/04_subscriptions.sql`, `db/seed/05_history.sql` (lines 1-80), `db/README.md`, `db/internal_tables.yaml`, `db/sealed.yaml`, `db/migrations.sum`, `db/migrations/0001,0004,0007,0009,0010`, `internal/dispatch/legacy.go`, `internal/dispatch/loops.go`, `internal/dispatch/dispatcher.go`, `internal/dispatch/fanout.go`, `internal/dispatch/changes.go`, `pkg/natsx/streams.go`, `pkg/natsx/conn.go`, `deploy/services.yaml`, `deploy/env/relay.env`, `deploy/nats/streams.yaml`, `deploy/nats/streams.lock`, `deploy/ops/0000`–`0003`, `tools/gate/allowlist.yaml`, `tools/gate/h1.go`, `tools/gate/h2.go`, `tools/gate/h3.go` (send path), `tools/gate/h5.go` (head), `tools/gate/conventions.go`, `tools/gate/gate.go` (header), `tools/gate/helpers.go` (grep), `cmd/relayctl/deploy.go` (ops, streams, build), `cmd/relayctl/run.go` (up/down), `cmd/relayctl/inspect.go` (emit, audit outbox, apiConn), `cmd/relayctl/verify.go` (head), `cmd/relay-api/main.go`, `pkg/apierr/apierr.go`, `pkg/signing/legacy.go`, `internal/worker/handle.go` (deliver), `internal/ops/registry.go` (head); repo-wide greps for `legacy`, `bridge`, `8088`, `LegacySource`.

Per cause:
- RC1: `internal/billingsim/billingsim.go`, `cmd/billing-sim/main.go`, `internal/bridge/handler.go`
- RC2: `api/relay/v1/events.proto`, `api/rpc_registry.yaml`, `internal/api/events.go`, `internal/auth/*`, `internal/idem/idem.go`, `tools/gate/h2.go`
- RC3: `db/seed/02_api_keys.sql`, `internal/auth/interceptor.go`, ADR 0009, `docs/runbooks/retire-a-path.md`
- RC4: `deploy/services.yaml`, `deploy/env/relay.env`, `deploy/nats/streams.yaml`/`.lock`, `internal/dispatch/loops.go`/`legacy.go`/`dispatcher.go`, `pkg/natsx/streams.go`, `tools/gate/conventions.go` (C9), `tools/gate/h1.go` + `allowlist.yaml`, `cmd/relayctl/deploy.go`
- RC5: `api/relay/v1/events.proto`, `api/proto.lock`, `tools/protolint/lock.go`, `api/gen.sum`, `internal/store/events.go`
- RC6: `internal/bridge/handler.go`, `internal/dispatch/legacy.go`, `internal/dispatch/fanout.go`, `internal/dispatch/changes.go`, `db/seed/05_history.sql`, ADR 0001, `cmd/relayctl/inspect.go` (audit outbox), `cmd/relayctl/deploy.go` (component order)
- RC7: `docs/architecture.md`, `README.md`, ADR 0001/0010, `tools/gate/h3.go`
