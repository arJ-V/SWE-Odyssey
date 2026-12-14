//go:build integration

package pg_test

// Transactions, retries, savepoints and advisory locks against a real Postgres (go test -tags
// integration with libpq's environment). Each test works in a schema of its own, dropped after.
// The pools are made with pgxpool from the environment, never pg.Open (which reads the
// workstation's credentials file).

import (
	"context"
	"errors"
	"fmt"
	"math/rand"
	"os"
	"sync"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"streamyard/pkg/pg"
)

func testPool(t *testing.T, app string) (*pgxpool.Pool, string) {
	t.Helper()
	if os.Getenv("PGHOST") == "" && os.Getenv("PGDATABASE") == "" {
		t.Skip("no Postgres: set PGHOST/PGDATABASE (libpq environment) to run the integration tests")
	}
	ctx := context.Background()
	schema := fmt.Sprintf("sy_pg_test_%d_%d", os.Getpid(), rand.Intn(1_000_000))
	cfg, err := pgxpool.ParseConfig("")
	if err != nil {
		t.Fatal(err)
	}
	cfg.ConnConfig.RuntimeParams["search_path"] = schema
	cfg.ConnConfig.RuntimeParams["application_name"] = app
	cfg.MaxConns = 6
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, "CREATE SCHEMA "+schema); err != nil {
		pool.Close()
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_, _ = pool.Exec(context.Background(), "DROP SCHEMA "+schema+" CASCADE")
		pool.Close()
	})
	return pool, schema
}

func TestSerializableConflictIsRetriedToOneOutcome(t *testing.T) {
	pool, _ := testPool(t, "pg-test")
	ctx := context.Background()
	if _, err := pool.Exec(ctx, `CREATE TABLE totals (store_id int PRIMARY KEY, gross_minor bigint NOT NULL);
INSERT INTO totals VALUES (207, 0), (209, 0)`); err != nil {
		t.Fatal(err)
	}
	// Each writer reads the sum of both rows and writes it plus its amount into its own row:
	// under serializable isolation one of two concurrent writers must fail and run again.
	var mu sync.Mutex
	runs := 0
	writer := func(store int, amount int64, ready *sync.WaitGroup, release chan struct{}) error {
		first := true
		return pg.Tx(ctx, pool, pg.TxOptions{Isolation: pgx.Serializable, Retries: 5, RetryPause: 5 * time.Millisecond}, func(tx pgx.Tx) error {
			mu.Lock()
			runs++
			mu.Unlock()
			var sum int64
			if err := tx.QueryRow(ctx, `SELECT sum(gross_minor) FROM totals`).Scan(&sum); err != nil {
				return err
			}
			if first {
				first = false
				ready.Done()
				<-release
			}
			_, err := tx.Exec(ctx, `UPDATE totals SET gross_minor = $1 WHERE store_id = $2`, sum+amount, store)
			return err
		})
	}
	var ready, done sync.WaitGroup
	release := make(chan struct{})
	ready.Add(2)
	done.Add(2)
	errs := make([]error, 2)
	for i, w := range []struct {
		store  int
		amount int64
	}{{207, 100}, {209, 1000}} {
		go func() { defer done.Done(); errs[i] = writer(w.store, w.amount, &ready, release) }()
	}
	ready.Wait()
	close(release)
	done.Wait()
	for _, err := range errs {
		if err != nil {
			t.Fatalf("a writer failed: %v", err)
		}
	}
	if runs < 3 {
		t.Errorf("%d runs: the conflict was not met (want one writer run again)", runs)
	}
	var a, b int64
	if err := pool.QueryRow(ctx, `SELECT (SELECT gross_minor FROM totals WHERE store_id = 207), (SELECT gross_minor FROM totals WHERE store_id = 209)`).Scan(&a, &b); err != nil {
		t.Fatal(err)
	}
	// One serial order: 100 then 1100, or 1000 then 1100.
	if !(a == 100 && b == 1100) && !(a == 1100 && b == 1000) {
		t.Errorf("totals 207=%d 209=%d are not the result of either serial order", a, b)
	}
}

func TestStatementTimeoutIsTransientAndLocal(t *testing.T) {
	pool, _ := testPool(t, "pg-test")
	ctx := context.Background()
	err := pg.Tx(ctx, pool, pg.TxOptions{StatementTimeout: 50 * time.Millisecond}, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `SELECT pg_sleep(1)`)
		return err
	})
	if pg.Code(err) != pg.CodeQueryCanceled || !pg.IsTransient(err) {
		t.Fatalf("a statement over its timeout: %v (code %q)", err, pg.Code(err))
	}
	// SET LOCAL ended with the transaction: the next one on any connection has no timeout.
	for i := 0; i < 3; i++ {
		if err := pg.Tx(ctx, pool, pg.TxOptions{}, func(tx pgx.Tx) error {
			_, err := tx.Exec(ctx, `SELECT pg_sleep(0.1)`)
			return err
		}); err != nil {
			t.Fatalf("the timeout leaked into the pool: %v", err)
		}
	}
	err = pg.Tx(ctx, pool, pg.Snapshot, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `CREATE TABLE nope (x int)`)
		return err
	})
	if pg.Code(err) != pg.CodeReadOnlyTransaction || pg.IsTransient(err) {
		t.Errorf("a write in a snapshot: %v", err)
	}
}

func TestAdvisoryLocksExcludeAndShowTheirHolder(t *testing.T) {
	pool, _ := testPool(t, "sy-finance-export")
	other, _ := testPool(t, "sy-ops")
	ctx := context.Background()
	name := fmt.Sprintf("export-%d", rand.Int63())

	l, err := pg.TryLock(ctx, pool, name)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := pg.TryLock(ctx, other, name); !errors.Is(err, pg.ErrLocked) {
		t.Fatalf("a second session took a held lock: %v", err)
	}
	h, err := pg.Holder(ctx, other, name)
	if err != nil || h == nil || h.Application != "sy-finance-export" {
		t.Fatalf("holder %+v, %v", h, err)
	}
	start := time.Now()
	if _, err := pg.AcquireLock(ctx, other, name, 150*time.Millisecond, 20*time.Millisecond); !errors.Is(err, pg.ErrLocked) || time.Since(start) < 150*time.Millisecond {
		t.Fatalf("AcquireLock on a held lock: %v after %s", err, time.Since(start))
	}
	go func() { time.Sleep(100 * time.Millisecond); _ = l.Release(ctx) }()
	got, err := pg.AcquireLock(ctx, other, name, 5*time.Second, 20*time.Millisecond)
	if err != nil {
		t.Fatalf("after the release: %v", err)
	}
	if h, _ := pg.Holder(ctx, pool, name); h == nil || h.Application != "sy-ops" {
		t.Errorf("holder after the hand-over: %+v", h)
	}
	if err := got.Release(ctx); err != nil {
		t.Fatal(err)
	}
	if err := got.Release(ctx); err != nil {
		t.Errorf("a second Release: %v", err)
	}
	if h, _ := pg.Holder(ctx, pool, name); h != nil {
		t.Errorf("a released lock has a holder: %+v", h)
	}

	ran := false
	if err := pg.WithLock(ctx, pool, name, time.Second, func(context.Context) error { ran = true; return nil }); err != nil || !ran {
		t.Errorf("WithLock: %v, ran %v", err, ran)
	}
}

func TestALockGoesWithItsConnection(t *testing.T) {
	pool, _ := testPool(t, "pg-test")
	ctx := context.Background()
	name := fmt.Sprintf("conn-%d", rand.Int63())
	cfg, err := pgx.ParseConfig("")
	if err != nil {
		t.Fatal(err)
	}
	conn, err := pgx.ConnectConfig(ctx, cfg)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := conn.Exec(ctx, `SELECT pg_advisory_lock($1)`, pg.LockKey(name)); err != nil {
		t.Fatal(err)
	}
	if _, err := pg.TryLock(ctx, pool, name); !errors.Is(err, pg.ErrLocked) {
		t.Fatalf("held by another connection: %v", err)
	}
	conn.Close(ctx) // the process holding it dies
	l, err := pg.AcquireLock(ctx, pool, name, 5*time.Second, 20*time.Millisecond)
	if err != nil {
		t.Fatalf("the server did not release a closed session's lock: %v", err)
	}
	_ = l.Release(ctx)
}
