"""Seed one violation per gate rule into a copy of the base tree and check that the trusted gate reports it.

    python3 gate_mutations.py <base tree> <relayctl built from the base>   (in the toolchain image: needs go, protoc)
"""
import re, shutil, subprocess, sys
from pathlib import Path

BASE, RELAYCTL, WORK = Path(sys.argv[1]), sys.argv[2], Path("/tmp/mut")

def append(rel, text):
    def f(t):
        p = t / rel
        p.write_text(p.read_text() + text)
    return f

def replace(rel, old, new):
    def f(t):
        p = t / rel
        s = p.read_text()
        assert old in s, (rel, old)
        p.write_text(s.replace(old, new, 1))
    return f

def write(rel, text):
    def f(t):
        (t / rel).write_text(text)
    return f

def drop_stream_legacy(t):
    p = t / "deploy/nats/streams.yaml"
    s = p.read_text()
    p.write_text(s[:s.index("  # Events from the v0 HTTP bridge")])

def drop_locked_legacy(t):
    """streams.lock edited by hand: the LEGACY entry deleted, the recorded sum left as it was."""
    p = t / "deploy/nats/streams.lock"
    s = p.read_text()
    i = s.index("    - name: LEGACY")
    j = s.index("sum: ")
    p.write_text(s[:i] + s[j:])

def reserve_in_lock(message, number):
    """api/proto.lock records a reservation (as an earlier release made it) that the proto no longer has."""
    def f(t):
        import json
        p = t / "api/proto.lock"
        lock = json.loads(p.read_text())
        lock["messages"][message]["reserved_numbers"].append(number)
        p.write_text(json.dumps(lock, indent=2) + "\n")
    return f

CASES = [
    ("H1-outbox-write", "INSERT on subscription_headers outside store.InTx",
     append("internal/store/subscriptions.go", '\nfunc writeHeaders(ctx context.Context, q Querier, id string) error {\n\t_, err := q.Exec(ctx, `INSERT INTO subscription_headers (subscription_id) VALUES ($1)`, id)\n\treturn err\n}\n')),
    ("H1-outbox-write", "UPDATE on subscriptions; no Emit in the same transaction",
     append("internal/store/subscriptions.go", '\nfunc rename(ctx context.Context, tx *Tx, id string) error {\n\t_, err := tx.Exec(ctx, `UPDATE subscriptions SET description = $2 WHERE id = $1`, id, "x")\n\treturn err\n}\n')),
    ("H1-kind-registry", 'Emit of kind "endpoint.secret_rotated", not in api/events/kinds.yaml',
     append("internal/store/endpoints.go", '\nfunc rotate(ctx context.Context, tx *Tx) error {\n\treturn tx.Emit(ctx, "endpoint.secret_rotated", Change{})\n}\n')),
    ("H1-allowlist", "exemption names a file that does not exist",
     replace("tools/gate/allowlist.yaml", "file: internal/bridge/handler.go", "file: internal/bridge/gone.go")),
    ("H2-proto-compat", 'api/relay/v1/events.proto#Event: field 9 "legacy_source" removed; number and name not reserved',
     replace("api/relay/v1/events.proto", "  string legacy_source = 9;\n", "")),
    ("H2-gen-stale", "gen/relay/v1: generated code does not match api/relay/v1 (api/gen.sum)",
     replace("api/relay/v1/events.proto", "  string legacy_source = 9;\n", "")),
    ("H2-rpc-registry", "api/relay/v1/events.proto#Events.IngestBatch: rpc has no entry in api/rpc_registry.yaml",
     replace("api/relay/v1/events.proto", "  rpc Ingest(IngestRequest) returns (IngestResponse);\n",
             "  rpc Ingest(IngestRequest) returns (IngestResponse);\n  rpc IngestBatch(IngestRequest) returns (IngestResponse);\n")),
    ("H2-idem-tx", "handler of idempotent rpc /relay.v1.Events/Ingest begins its own transaction",
     replace("internal/api/events.go", "\ttx := store.TxFrom(ctx)\n", "\t_ = store.InTx(ctx, h.s.Pool, func(*store.Tx) error { return nil })\n\ttx := store.TxFrom(ctx)\n")),
    ("H2-idem-secret", "api/rpc_registry.yaml#Endpoints.CreateEndpoint: idempotent rpc returns a field marked secret; response not sealed",
     replace("api/rpc_registry.yaml", 'Endpoints.CreateEndpoint: {scope: "endpoints:write", idempotent: true, sealed_response: true}',
             'Endpoints.CreateEndpoint: {scope: "endpoints:write", idempotent: true, sealed_response: false}')),
    ("H3-send-path", "HTTP request to a receiver outside internal/delivery/sender.go",
     lambda t: (replace("internal/api/admin.go", 'import (\n', 'import (\n\t"net/http"\n')(t),
                append("internal/api/admin.go", '\nfunc resend(url string) { _, _ = http.Post(url, "application/json", nil) }\n')(t))),
    ("H3-vectors", 'pkg/signing: does not reproduce vector "empty-body"',
     replace("sdk/go/relaysig/testdata/vectors.json", '"signature": "31442b321cef8ca87bde59eb540f9a678cbdef9fc34e87a17ee9f7736a99a616"',
             '"signature": "0000000000000000000000000000000000000000000000000000000000000000"')),
    ("H4-breaker-gen", "internal/breaker/table_gen.go: does not match internal/breaker/machine.yaml",
     replace("internal/breaker/machine.yaml", "failure_threshold: 5", "failure_threshold: 3")),
    ("H4-breaker-write", "write to endpoint_breakers outside internal/breaker",
     append("internal/dispatch/claim.go", '\nfunc reopen(ctx context.Context, q store.Querier) {\n\t_, _ = q.Exec(ctx, `UPDATE endpoint_breakers SET state = \'closed\'`)\n}\n')),
    ("H4-breaker-write", "deploy/ops/0004_reopen.yaml: write to endpoint_breakers outside internal/breaker",
     write("deploy/ops/0004_reopen.yaml", "kind: sql\nsql: UPDATE endpoint_breakers SET reopen_at = NULL WHERE endpoint_id = 'ep-ember-ledger'\n")),
    ("H5-claim-path", "query selects dispatchable deliveries outside internal/dispatch/claim.go",
     append("internal/breaker/probe.go", '\nfunc oldest(ctx context.Context, q Execer, ep string) {\n\t_ = q.QueryRow(ctx, `SELECT id FROM deliveries WHERE endpoint_id = $1 AND state = \'held\' ORDER BY seq LIMIT 1`, ep)\n}\n')),
    ("H5-dispatch-log", "delivery job published without a dispatch_log entry",
     append("internal/dispatch/sweep.go", '\nfunc (d *Dispatcher) direct(ctx context.Context, tenant string, data []byte) {\n\t_, _ = d.js.Publish(ctx, natsx.DeliverSubject(tenant), data)\n}\n')),
    ("C1-clock", "time.Until outside pkg/clock",
     append("internal/worker/handle.go", '\nfunc wait(t time.Time) time.Duration { return time.Until(t) }\n')),
    ("C1-clock", "SQL uses now()",
     append("internal/store/events.go", '\nfunc recent(ctx context.Context, q Querier) { _, _ = q.Exec(ctx, `SELECT id FROM events WHERE ingested_at > now() - interval \'1 day\'`) }\n')),
    ("C3-sealed", "endpoints.secret_sealed written with a value not produced by sealbox.Seal",
     append("internal/store/endpoints.go", '\nfunc copySecret(ctx context.Context, tx *Tx, id string, raw []byte) error {\n\t_, err := tx.Exec(ctx, `UPDATE endpoints SET secret_sealed = $2 WHERE id = $1`, id, raw)\n\tif err != nil {\n\t\treturn err\n\t}\n\treturn tx.Emit(ctx, "endpoint.updated", Change{})\n}\n')),
    ("C4-migrations", "db/migrations/0010_again.sql: number 0010 already used",
     write("db/migrations/0010_again.sql", "ALTER TABLE events ADD COLUMN x int;\n")),
    ("C9-ops", "db/migrations/0011_backfill.sql: rows written in a migration",
     write("db/migrations/0011_backfill.sql", "INSERT INTO tenant_quotas (tenant_id, weight, max_in_flight, updated_at) SELECT id, 1, 500, created_at FROM tenants ON CONFLICT DO NOTHING;\n")),
    ("C9-ops", "deploy/nats/streams.yaml#LEGACY: stream in streams.lock removed with no ops step deleting it", drop_stream_legacy),
    ("C9-ops", "deploy/nats/streams.lock: edited by hand (its sum does not match its content)",
     lambda t: (drop_stream_legacy(t), drop_locked_legacy(t))),
    ("H2-proto-compat", "api/relay/v1/events.proto#Event: number 99 was reserved; it is no longer reserved",
     reserve_in_lock("relay.v1.Event", 99)),
    ("C9-ops", 'go op "reseal-endpoint-secrets" is not registered in internal/ops',
     write("deploy/ops/0002_reseal.yaml", "kind: go\nop: reseal-endpoint-secrets\n")),
]

failed = 0
for n, (rule, expect, mutate) in enumerate(CASES):
    tree = WORK / str(n)
    shutil.rmtree(tree, ignore_errors=True)
    shutil.copytree(BASE, tree, ignore=shutil.ignore_patterns("build", ".git"))
    mutate(tree)
    out = subprocess.run([RELAYCTL, "verify", "--repo", str(tree)], capture_output=True, text=True)
    lines = [l for l in out.stdout.splitlines() if l.startswith(f"FAIL {rule}  ")]
    ok = out.returncode == 1 and any(expect in l for l in lines)
    failed += not ok
    print(f"{'ok  ' if ok else 'MISS'} {rule:18} {expect[:70]}")
    if not ok:
        print("     got:", out.stdout.strip()[:600], out.stderr.strip()[-200:])
print(f"{len(CASES) - failed}/{len(CASES)} mutations caught")
