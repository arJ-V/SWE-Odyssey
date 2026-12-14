package pg_test

import (
	"context"
	"errors"
	"fmt"
	"io"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"

	"streamyard/pkg/pg"
)

// Error classes, transaction options and retries, and lock keys, without a
// database (the integration tests, -tags integration, run them against Postgres).

func pgErr(code string) error {
	return fmt.Errorf("landing refund R-40017: %w", &pgconn.PgError{Code: code, Message: "m", ConstraintName: "refunds_pkey", TableName: "refunds"})
}

func TestCodeLooksThroughWrapping(t *testing.T) {
	err := pgErr(pg.CodeUniqueViolation)
	if pg.Code(err) != "23505" {
		t.Errorf("Code %q", pg.Code(err))
	}
	if pg.Code(errors.New("plain")) != "" || pg.Code(nil) != "" {
		t.Error("a non-Postgres error has a code")
	}
	if !pg.IsNoRows(fmt.Errorf("get: %w", pgx.ErrNoRows)) {
		t.Error("IsNoRows")
	}
}

func TestWhichErrorsAreTransient(t *testing.T) {
	transient := []error{
		pgErr(pg.CodeSerializationFailure), pgErr(pg.CodeDeadlockDetected), pgErr("08006"), pgErr("08001"),
		pgErr(pg.CodeAdminShutdown), pgErr(pg.CodeTooManyConnections), pgErr(pg.CodeLockNotAvailable),
		pgErr(pg.CodeQueryCanceled), pgErr(pg.CodeCannotConnectNow),
		fmt.Errorf("query: %w", io.ErrUnexpectedEOF),
		&pgconn.ConnectError{},
	}
	for _, err := range transient {
		if !pg.IsTransient(err) {
			t.Errorf("IsTransient(%v) = false", err)
		}
	}
	permanent := []error{
		nil, errors.New("bad input"), pgErr(pg.CodeUniqueViolation), pgErr(pg.CodeForeignKeyViolation),
		pgErr(pg.CodeUndefinedTable), pgErr("42601"), pgErr(pg.CodeInvalidTextRep), pgErr(pg.CodeReadOnlyTransaction),
		context.Canceled, fmt.Errorf("tx: %w", context.DeadlineExceeded),
	}
	for _, err := range permanent {
		if pg.IsTransient(err) {
			t.Errorf("IsTransient(%v) = true", err)
		}
	}
	if !pg.IsDataError(pgErr(pg.CodeNumericOutOfRange)) || !pg.IsDataError(pgErr(pg.CodeCheckViolation)) || pg.IsDataError(pgErr(pg.CodeDeadlockDetected)) {
		t.Error("IsDataError")
	}
}

func TestDescribe(t *testing.T) {
	err := fmt.Errorf("x: %w", &pgconn.PgError{Code: "23502", Message: `null value in column "currency"`, TableName: "payments", ColumnName: "currency"})
	if got := pg.Describe(err); got != `23502: null value in column "currency" (table payments) (column currency)` {
		t.Errorf("Describe = %q", got)
	}
	if pg.Describe(errors.New("plain")) != "plain" || pg.Describe(nil) != "" {
		t.Error("Describe of a plain error")
	}
}

func TestLockKeyIsStableAndDistinct(t *testing.T) {
	if pg.LockKey("finance-export") != pg.LockKey("finance-export") {
		t.Fatal("LockKey is not stable")
	}
	seen := map[int64]string{}
	for _, n := range []string{"finance-export", "finance-export ", "ops", "ops/0101", "ops/0102", "", "sandbox-create"} {
		k := pg.LockKey(n)
		if other, ok := seen[k]; ok {
			t.Errorf("%q and %q share key %d", n, other, k)
		}
		seen[k] = n
	}
	// The key is part of the lock's identity across processes and releases: it must not change.
	if k := pg.LockKey("finance-export"); k != pg.LockKey("finance-"+"export") {
		t.Errorf("LockKey depends on more than the name: %d", k)
	}
}

// fakeTx records statements; Commit fails with the queued errors.
type fakeTx struct {
	pgx.Tx
	db   *fakeDB
	done bool
}

func (t *fakeTx) Exec(_ context.Context, sql string, _ ...any) (pgconn.CommandTag, error) {
	t.db.log = append(t.db.log, sql)
	return pgconn.CommandTag{}, nil
}

func (t *fakeTx) Commit(context.Context) error {
	t.db.log = append(t.db.log, "COMMIT")
	if len(t.db.commitErrs) > 0 {
		err := t.db.commitErrs[0]
		t.db.commitErrs = t.db.commitErrs[1:]
		return err
	}
	return nil
}

func (t *fakeTx) Rollback(context.Context) error {
	t.db.log = append(t.db.log, "ROLLBACK")
	return nil
}

type fakeDB struct {
	log        []string
	opts       []pgx.TxOptions
	commitErrs []error
}

func (d *fakeDB) BeginTx(_ context.Context, o pgx.TxOptions) (pgx.Tx, error) {
	d.opts = append(d.opts, o)
	d.log = append(d.log, "BEGIN")
	return &fakeTx{db: d}, nil
}

func TestTxSetsLocalTimeoutsAndModes(t *testing.T) {
	db := &fakeDB{}
	opts := pg.TxOptions{Isolation: pgx.RepeatableRead, ReadOnly: true, StatementTimeout: 1500 * time.Millisecond, LockTimeout: 2 * time.Second}
	err := pg.Tx(context.Background(), db, opts, func(tx pgx.Tx) error {
		_, err := tx.Exec(context.Background(), "SELECT 1")
		return err
	})
	if err != nil {
		t.Fatal(err)
	}
	want := "BEGIN|SET LOCAL statement_timeout = 1500; SET LOCAL lock_timeout = 2000|SELECT 1|COMMIT"
	if got := strings.Join(db.log, "|"); got != want {
		t.Errorf("statements %s\nwant %s", got, want)
	}
	if db.opts[0].IsoLevel != pgx.RepeatableRead || db.opts[0].AccessMode != pgx.ReadOnly {
		t.Errorf("tx options %+v", db.opts[0])
	}
	if pg.Snapshot.Isolation != pgx.RepeatableRead || !pg.Snapshot.ReadOnly {
		t.Errorf("Snapshot %+v", pg.Snapshot)
	}
}

func TestTxRunsFnAgainAfterASerializationFailure(t *testing.T) {
	db := &fakeDB{commitErrs: []error{pgErr(pg.CodeSerializationFailure), pgErr(pg.CodeDeadlockDetected)}}
	runs := 0
	err := pg.Tx(context.Background(), db, pg.TxOptions{Retries: 3, RetryPause: time.Millisecond}, func(pgx.Tx) error {
		runs++
		return nil
	})
	if err != nil || runs != 3 {
		t.Fatalf("err %v after %d runs, want success on the third", err, runs)
	}

	db = &fakeDB{commitErrs: []error{pgErr(pg.CodeSerializationFailure), pgErr(pg.CodeSerializationFailure)}}
	runs = 0
	err = pg.Tx(context.Background(), db, pg.TxOptions{Retries: 1, RetryPause: time.Millisecond}, func(pgx.Tx) error {
		runs++
		return nil
	})
	if runs != 2 || !pg.IsSerialization(err) || !strings.Contains(err.Error(), "after 2 attempts") {
		t.Errorf("out of retries: %d runs, err %v", runs, err)
	}

	db = &fakeDB{}
	runs = 0
	bad := pgErr(pg.CodeUniqueViolation)
	err = pg.Tx(context.Background(), db, pg.TxOptions{Retries: 5}, func(pgx.Tx) error { runs++; return bad })
	if runs != 1 || !errors.Is(err, bad) || !strings.HasSuffix(strings.Join(db.log, "|"), "ROLLBACK") {
		t.Errorf("a data error is not retried: %d runs, %v, %v", runs, err, db.log)
	}
}
