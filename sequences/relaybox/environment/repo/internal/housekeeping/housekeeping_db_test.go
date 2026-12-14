package housekeeping

import (
	"context"
	"testing"
	"time"

	"relaybox.invalid/relay/internal/testdb"
)

func TestPruneIdempotencyRemovesOnlyExpiredRows(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	now := testdb.Epoch
	for i, expires := range []time.Time{now.Add(-time.Hour), now.Add(-time.Minute), now, now.Add(time.Hour)} {
		if _, err := pool.Exec(ctx, `INSERT INTO idempotency_keys (key_id, rpc, request_id, response, created_at, expires_at)
			VALUES ('key-a', 'Events.Ingest', $1, '\x00', $2, $3)`, string(rune('a'+i)), expires.Add(-24*time.Hour),
			expires); err != nil {
			t.Fatal(err)
		}
	}
	n, err := PruneIdempotency(ctx, pool)
	if err != nil || n != 3 {
		t.Fatalf("pruned %d, %v; want the 3 rows expired at or before now", n, err)
	}
	var left int
	if err := pool.QueryRow(ctx, `SELECT count(*) FROM idempotency_keys`).Scan(&left); err != nil || left != 1 {
		t.Fatalf("%d rows left, %v", left, err)
	}
}

func TestRunOnlyWhileHeld(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	if _, err := pool.Exec(ctx, `INSERT INTO idempotency_keys (key_id, rpc, request_id, response, created_at, expires_at)
		VALUES ('key-a', 'Events.Ingest', 'r1', '\x00', $1, $2)`, testdb.Epoch.Add(-48*time.Hour), testdb.Epoch.Add(-24*time.Hour)); err != nil {
		t.Fatal(err)
	}
	short, cancel := context.WithTimeout(ctx, 200*time.Millisecond)
	Run(short, pool, func() bool { return false }, 10*time.Millisecond, t.Logf)
	cancel()
	var n int
	if err := pool.QueryRow(ctx, `SELECT count(*) FROM idempotency_keys`).Scan(&n); err != nil || n != 1 {
		t.Fatalf("pruned without the lease: %d, %v", n, err)
	}
	short, cancel = context.WithTimeout(ctx, 200*time.Millisecond)
	Run(short, pool, func() bool { return true }, 10*time.Millisecond, t.Logf)
	cancel()
	if err := pool.QueryRow(ctx, `SELECT count(*) FROM idempotency_keys`).Scan(&n); err != nil || n != 0 {
		t.Fatalf("not pruned with the lease: %d, %v", n, err)
	}
}
