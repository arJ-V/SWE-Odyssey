package importer

import (
	"context"
	"errors"
	"testing"
	"time"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/internal/testdb"
)

func TestStorePacesAndCounts(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		if _, err := tx.Exec(ctx, `INSERT INTO plans (name, weight, description, created_at) VALUES ('basic', 1, '', $1)`,
			testdb.Epoch); err != nil {
			return err
		}
		for _, id := range []string{"t-one", "t-two"} {
			if _, err := store.CreateTenant(ctx, tx, store.Tenant{ID: id, Name: id, Plan: "basic"}); err != nil {
				return err
			}
		}
		return nil
	}); err != nil {
		t.Fatal(err)
	}
	real := time.Date(2026, 3, 1, 14, 0, 0, 0, time.UTC)
	im := &Importer{Pacing: Pacing{Rate: 100, Burst: 600}, Real: func() time.Time { return real }}
	day := testdb.Epoch.Add(-48 * time.Hour)

	var first Result
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		var err error
		first, err = im.Store(ctx, tx, "t-one", "imp-history", batch(500, day))
		return err
	}); err != nil {
		t.Fatal(err)
	}
	if !first.Started || len(first.EventIDs) != 500 {
		t.Fatalf("first batch: started %v, %d ids", first.Started, len(first.EventIDs))
	}

	err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		_, err := im.Store(ctx, tx, "t-one", "imp-history", batch(500, day))
		return err
	})
	var paced *PacedError
	if !errors.As(err, &paced) || paced.RetryAfter != 4*time.Second {
		t.Fatalf("second batch at once: %v", err)
	}

	real = real.Add(4 * time.Second)
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		_, err := im.Store(ctx, tx, "t-one", "imp-history", batch(500, day.Add(time.Hour)))
		return err
	}); err != nil {
		t.Fatalf("after the wait: %v", err)
	}

	err = store.InTx(ctx, pool, func(tx *store.Tx) error {
		_, err := im.Store(ctx, tx, "t-two", "imp-history", batch(1, day))
		return err
	})
	if !errors.Is(err, ErrOtherTenant) {
		t.Fatalf("another tenant's import id: %v", err)
	}

	got, err := Get(ctx, pool, "imp-history")
	if err != nil {
		t.Fatal(err)
	}
	if got.Events != 1000 || got.Batches != 2 || !got.FirstOccurred.Equal(day) || !got.LastOccurred.Equal(day.Add(time.Hour)) {
		t.Fatalf("import: %+v", got)
	}
	var events, outbox int
	if err := pool.QueryRow(ctx, `SELECT count(*) FROM events WHERE tenant_id = 't-one' AND source = 'import:imp-history'`).
		Scan(&events); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `SELECT count(*) FROM outbox_events WHERE kind = 'event.ingested' AND tenant_id = 't-one'`).
		Scan(&outbox); err != nil {
		t.Fatal(err)
	}
	if events != 1000 || outbox != 1000 {
		t.Fatalf("%d events, %d event.ingested rows; want 1000 each (an import fans out like ingest)", events, outbox)
	}
	list, err := List(ctx, pool, "t-one", 10)
	if err != nil || len(list) != 1 {
		t.Fatalf("list: %d, %v", len(list), err)
	}
}
