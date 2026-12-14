package auditexport

import (
	"context"
	"net/http"
	"strings"
	"testing"
	"time"

	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/internal/testdb"
	"relaybox.invalid/relay/pkg/sealbox"
)

type siem struct {
	codes  []int
	bodies []string
	secret []string
}

func (s *siem) Send(_ context.Context, r delivery.Request) delivery.Result {
	s.bodies = append(s.bodies, string(r.Body))
	s.secret = append(s.secret, r.Secret)
	code := 200
	if len(s.codes) > 0 {
		code, s.codes = s.codes[0], s.codes[1:]
	}
	return delivery.Result{Status: code, Header: http.Header{}}
}

func audit(t *testing.T, ctx context.Context, tx *store.Tx, seq int, tenant, kind, aggregate, data string) {
	t.Helper()
	if _, err := tx.Exec(ctx, `INSERT INTO audit_log (outbox_seq, tenant_id, kind, aggregate, aggregate_id, payload, recorded_at)
		VALUES ($1, $2, $3, $4, 'obj-1', jsonb_build_object('data', $5::jsonb), $6)`, seq, tenant, kind, aggregate, data,
		testdb.Epoch); err != nil {
		t.Fatal(err)
	}
}

func TestExporterShipsEachEntryOnceAndRetries(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	t.Setenv(sealbox.KeyEnv, strings.Repeat("ef", 32))
	var sink Sink
	var token string
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		if _, err := tx.Exec(ctx, `INSERT INTO plans (name, weight, description, created_at) VALUES ('basic', 1, '', $1)`,
			testdb.Epoch); err != nil {
			return err
		}
		for _, id := range []string{"t-a", "t-b"} {
			if _, err := store.CreateTenant(ctx, tx, store.Tenant{ID: id, Name: id, Plan: "basic"}); err != nil {
				return err
			}
		}
		var err error
		sink, token, err = Create(ctx, tx, Spec{TenantID: "t-a", URL: "https://siem.example/in", From: "now"})
		return err
	}); err != nil {
		t.Fatal(err)
	}
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		audit(t, ctx, tx, 1, "t-a", "subscription.updated", "subscription", `{"paused": true}`)
		audit(t, ctx, tx, 2, "t-b", "subscription.updated", "subscription", `{"paused": false}`)
		audit(t, ctx, tx, 3, "t-a", "endpoint.updated", "endpoint", `{"secret": "whsec_leak", "url": "https://r"}`)
		return nil
	}); err != nil {
		t.Fatal(err)
	}
	receiver := &siem{codes: []int{500}}
	real := time.Date(2026, 3, 1, 12, 0, 0, 0, time.UTC)
	x := &Exporter{Pool: pool, Sender: receiver, Instance: "audit-export-1", Batch: 10, Real: func() time.Time { return real }}

	if n, err := x.Step(ctx); err != nil || n != 0 {
		t.Fatalf("a refused batch: %d, %v", n, err)
	}
	if n, _ := x.Step(ctx); n != 0 || len(receiver.bodies) != 1 {
		t.Fatalf("retried inside the backoff: %d sends", len(receiver.bodies))
	}
	real = real.Add(6 * time.Second)
	if n, err := x.Step(ctx); err != nil || n != 2 {
		t.Fatalf("after the backoff: %d, %v", n, err)
	}
	if n, _ := x.Step(ctx); n != 0 || len(receiver.bodies) != 2 {
		t.Fatalf("shipped again: %d sends", len(receiver.bodies))
	}
	body := receiver.bodies[1]
	if strings.Contains(body, "whsec_leak") || !strings.Contains(body, `"secret":"[redacted]"`) {
		t.Fatalf("not redacted: %s", body)
	}
	if strings.Contains(body, `"paused":false`) {
		t.Fatalf("another tenant's entry was shipped: %s", body)
	}
	if receiver.secret[1] != token {
		t.Fatal("the batch was not signed with the sink's token")
	}
	got, err := Get(ctx, pool, sink.ID)
	if err != nil || got.Failures != 0 || got.AckedSeq == 0 || got.LastAckAt == nil {
		t.Fatalf("sink after ack: %+v, %v", got, err)
	}
	batches, err := Batches(ctx, pool, sink.ID, 10)
	if err != nil || len(batches) != 2 || batches[0].Outcome != "ok" || batches[1].Outcome != "server_error" {
		t.Fatalf("batches %+v, %v", batches, err)
	}
}

func TestSinkStartsNowOrAtTheBeginning(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	t.Setenv(sealbox.KeyEnv, strings.Repeat("ef", 32))
	var now, all Sink
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		if _, err := tx.Exec(ctx, `INSERT INTO plans (name, weight, description, created_at) VALUES ('basic', 1, '', $1)`,
			testdb.Epoch); err != nil {
			return err
		}
		if _, err := store.CreateTenant(ctx, tx, store.Tenant{ID: "t-a", Name: "a", Plan: "basic"}); err != nil {
			return err
		}
		audit(t, ctx, tx, 1, "t-a", "tenant.updated", "tenant", `{}`)
		var err error
		if now, _, err = Create(ctx, tx, Spec{TenantID: "t-a", URL: "https://a.example"}); err != nil {
			return err
		}
		all, _, err = Create(ctx, tx, Spec{TenantID: "t-a", URL: "https://b.example", From: "beginning"})
		return err
	}); err != nil {
		t.Fatal(err)
	}
	if now.AckedSeq == 0 || all.AckedSeq != 0 {
		t.Fatalf("now %d, beginning %d", now.AckedSeq, all.AckedSeq)
	}
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error { _, err := Delete(ctx, tx, now.ID); return err }); err != nil {
		t.Fatal(err)
	}
	live, err := List(ctx, pool, "t-a", false)
	if err != nil || len(live) != 1 || live[0].ID != all.ID {
		t.Fatalf("live sinks %+v, %v", live, err)
	}
}

func TestExporterFiltersAggregatesAndSpeaksCEF(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	t.Setenv(sealbox.KeyEnv, strings.Repeat("ef", 32))
	var sink Sink
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		if _, err := tx.Exec(ctx, `INSERT INTO plans (name, weight, description, created_at) VALUES ('basic', 1, '', $1)`,
			testdb.Epoch); err != nil {
			return err
		}
		if _, err := store.CreateTenant(ctx, tx, store.Tenant{ID: "t-a", Name: "a", Plan: "basic"}); err != nil {
			return err
		}
		var err error
		sink, _, err = Create(ctx, tx, Spec{TenantID: "t-a", URL: "https://siem.example/cef", Format: "cef",
			Aggregates: []string{"key"}})
		return err
	}); err != nil {
		t.Fatal(err)
	}
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		audit(t, ctx, tx, 1, "t-a", "subscription.updated", "subscription", `{"paused": true}`)
		audit(t, ctx, tx, 2, "t-a", "key.created", "key", `{"scopes": ["events:write"]}`)
		audit(t, ctx, tx, 3, "t-a", "key.updated", "key", `{"revoked": true}`)
		return nil
	}); err != nil {
		t.Fatal(err)
	}
	receiver := &siem{}
	x := &Exporter{Pool: pool, Sender: receiver, Instance: "audit-export-2", Real: func() time.Time { return testdb.Epoch }}
	if n, err := x.Step(ctx); err != nil || n != 2 {
		t.Fatalf("shipped %d, %v; want the 2 key entries", n, err)
	}
	lines := strings.Split(strings.TrimSpace(receiver.bodies[0]), "\n")
	if len(lines) != 2 || !strings.HasPrefix(lines[0], "CEF:0|relaybox|relay|1|key.created|key.created|7|") {
		t.Fatalf("CEF body:\n%s", receiver.bodies[0])
	}
	if strings.Contains(receiver.bodies[0], "subscription.updated") {
		t.Fatal("an aggregate the sink does not take was shipped")
	}
	got, _ := Get(ctx, pool, sink.ID)
	batches, _ := Batches(ctx, pool, sink.ID, 5)
	if got.AckedSeq != batches[0].LastSeq || batches[0].Instance != "audit-export-2" {
		t.Fatalf("acked %d, batch %+v", got.AckedSeq, batches[0])
	}
}

func TestDeletedSinksAreNotShipped(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	t.Setenv(sealbox.KeyEnv, strings.Repeat("ef", 32))
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		if _, err := tx.Exec(ctx, `INSERT INTO plans (name, weight, description, created_at) VALUES ('basic', 1, '', $1)`,
			testdb.Epoch); err != nil {
			return err
		}
		if _, err := store.CreateTenant(ctx, tx, store.Tenant{ID: "t-a", Name: "a", Plan: "basic"}); err != nil {
			return err
		}
		s, _, err := Create(ctx, tx, Spec{TenantID: "t-a", URL: "https://siem.example/x", From: "beginning"})
		if err != nil {
			return err
		}
		audit(t, ctx, tx, 1, "t-a", "tenant.updated", "tenant", `{}`)
		_, err = Delete(ctx, tx, s.ID)
		return err
	}); err != nil {
		t.Fatal(err)
	}
	receiver := &siem{}
	x := &Exporter{Pool: pool, Sender: receiver, Instance: "audit-export-1"}
	if n, err := x.Step(ctx); err != nil || n != 0 || len(receiver.bodies) != 0 {
		t.Fatalf("a deleted sink was shipped to: %d, %v", n, err)
	}
}
