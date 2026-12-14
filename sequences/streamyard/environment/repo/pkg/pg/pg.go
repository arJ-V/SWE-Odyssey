// Package pg opens the Postgres pool of a process (ADR 0014): libpq's environment (PGHOST,
// PGDATABASE, PGUSER, PGPASSWORD or PGPASSFILE), search path sy.
package pg

import (
	"context"
	"fmt"
	"os"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"streamyard/pkg/kafkax"
)

// Schema is the schema every table of the system lives in.
const Schema = "sy"

// Open returns a pool configured from the environment, falling back to the credentials file for
// the PG* settings the environment lacks.
func Open(ctx context.Context, maxConns int32) (*pgxpool.Pool, error) {
	for _, k := range []string{"PGHOST", "PGPORT", "PGDATABASE", "PGUSER", "PGPASSWORD", "PGSSLMODE"} {
		if os.Getenv(k) == "" {
			if v := kafkax.Lookup(k); v != "" {
				os.Setenv(k, v)
			}
		}
	}
	cfg, err := pgxpool.ParseConfig("")
	if err != nil {
		return nil, fmt.Errorf("pg: %w", err)
	}
	if maxConns > 0 {
		cfg.MaxConns = maxConns
	}
	cfg.ConnConfig.RuntimeParams["search_path"] = Schema
	cfg.ConnConfig.RuntimeParams["application_name"] = appName()
	cfg.MaxConnIdleTime = time.Minute
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		return nil, fmt.Errorf("pg: %w", err)
	}
	pctx, cancel := context.WithTimeout(ctx, 20*time.Second)
	defer cancel()
	if err := pool.Ping(pctx); err != nil {
		pool.Close()
		return nil, fmt.Errorf("pg: %w", err)
	}
	return pool, nil
}

func appName() string {
	if s := os.Getenv("SY_SERVICE"); s != "" {
		return s
	}
	if len(os.Args) > 0 {
		return os.Args[0]
	}
	return "streamyard"
}

// InTx runs fn in a transaction, committed when fn returns nil.
func InTx(ctx context.Context, pool *pgxpool.Pool, fn func(pgx.Tx) error) error {
	tx, err := pool.Begin(ctx)
	if err != nil {
		return err
	}
	if err := fn(tx); err != nil {
		_ = tx.Rollback(ctx)
		return err
	}
	return tx.Commit(ctx)
}
