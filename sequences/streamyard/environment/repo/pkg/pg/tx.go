package pg

// Transactions with options. InTx (pg.go) is the plain case; Tx adds what tools and operations
// ask for:
//
//   - an isolation level and read-only mode (a report reads one snapshot: repeatable read, read
//     only);
//   - local statement and lock timeouts (SET LOCAL, so they end with the transaction and never
//     leak into a pooled connection);
//   - running fn again after a serialization failure or deadlock, a bounded number of times with
//     a growing pause. fn must be safe to run again: it gets a fresh transaction each time and
//     everything the failed attempt wrote is gone.
//
// `streamctl ops plan` reads the ledger and the migrations in one Snapshot.

import (
	"context"
	"fmt"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// TxOptions are a transaction's settings. The zero value is InTx's: read committed, read write,
// no timeouts, no retry.
type TxOptions struct {
	Isolation        pgx.TxIsoLevel // pgx.Serializable, pgx.RepeatableRead, pgx.ReadCommitted; "" is the server's default
	ReadOnly         bool
	StatementTimeout time.Duration // 0: the session's
	LockTimeout      time.Duration // 0: the session's
	Retries          int           // further attempts after a serialization failure or deadlock
	RetryPause       time.Duration // first pause between attempts (doubles each time); 0: 50 ms
}

// Snapshot is the options of a consistent read: repeatable read, read only.
var Snapshot = TxOptions{Isolation: pgx.RepeatableRead, ReadOnly: true}

// Beginner is what Tx needs of a pool (a *pgxpool.Pool, or a test's own).
type Beginner interface {
	BeginTx(ctx context.Context, opts pgx.TxOptions) (pgx.Tx, error)
}

var _ Beginner = (*pgxpool.Pool)(nil)

// Tx runs fn in a transaction with the options, committed when fn returns nil and rolled back
// otherwise. After a serialization failure or deadlock (in fn or at commit) it runs fn again in a
// new transaction, up to opts.Retries more times. The error of the last attempt is returned.
func Tx(ctx context.Context, db Beginner, opts TxOptions, fn func(pgx.Tx) error) error {
	pause := opts.RetryPause
	if pause <= 0 {
		pause = 50 * time.Millisecond
	}
	for attempt := 0; ; attempt++ {
		err := txOnce(ctx, db, opts, fn)
		if err == nil || !IsSerialization(err) || attempt >= opts.Retries {
			if err != nil && attempt > 0 {
				return fmt.Errorf("pg: after %d attempts: %w", attempt+1, err)
			}
			return err
		}
		select {
		case <-ctx.Done():
			return err
		case <-time.After(pause):
		}
		pause *= 2
	}
}

func txOnce(ctx context.Context, db Beginner, opts TxOptions, fn func(pgx.Tx) error) error {
	mode := pgx.ReadWrite
	if opts.ReadOnly {
		mode = pgx.ReadOnly
	}
	tx, err := db.BeginTx(ctx, pgx.TxOptions{IsoLevel: opts.Isolation, AccessMode: mode})
	if err != nil {
		return err
	}
	if err := setLocal(ctx, tx, opts); err != nil {
		_ = tx.Rollback(ctx)
		return err
	}
	if err := fn(tx); err != nil {
		_ = tx.Rollback(ctx)
		return err
	}
	return tx.Commit(ctx)
}

func setLocal(ctx context.Context, tx pgx.Tx, opts TxOptions) error {
	var sets []string
	if opts.StatementTimeout > 0 {
		sets = append(sets, fmt.Sprintf("SET LOCAL statement_timeout = %d", opts.StatementTimeout.Milliseconds()))
	}
	if opts.LockTimeout > 0 {
		sets = append(sets, fmt.Sprintf("SET LOCAL lock_timeout = %d", opts.LockTimeout.Milliseconds()))
	}
	if len(sets) == 0 {
		return nil
	}
	_, err := tx.Exec(ctx, strings.Join(sets, "; "))
	return err
}
