// Package testdb gives a test its own copy of the relay schema in the Postgres named by
// RELAY_TEST_DATABASE_URL: a fresh schema with every migration of db/migrations and the reference
// seeds applied, dropped when the test ends. Without the variable a database test is skipped, so
// `go test ./...` runs anywhere; docs/runbooks/development.md shows how to run the database tests
// against the development database.
package testdb

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"sort"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/pkg/clock"
)

// Env names the database the tests may use. Each test gets its own schema in it.
const Env = "RELAY_TEST_DATABASE_URL"

// Epoch is the platform time New sets for a test: tests that need another time call clock.Use.
var Epoch = time.Date(2026, 1, 12, 9, 0, 0, 0, time.UTC)

// Root is the repository root (the directory with go.mod), found from this file.
func Root() string {
	_, file, _, ok := runtime.Caller(0)
	if !ok {
		panic("testdb: no caller")
	}
	dir := filepath.Dir(file)
	for {
		if _, err := os.Stat(filepath.Join(dir, "go.mod")); err == nil {
			return dir
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			panic("testdb: no go.mod above " + file)
		}
		dir = parent
	}
}

// New returns a pool whose search_path is a fresh schema holding the whole relay schema. It skips
// the test when RELAY_TEST_DATABASE_URL is not set.
func New(t testing.TB) *pgxpool.Pool {
	t.Helper()
	url := os.Getenv(Env)
	if url == "" {
		t.Skipf("%s is not set: database test skipped", Env)
	}
	ctx := context.Background()
	schema := "relay_t_" + randomHex(6)
	admin, err := pgxpool.New(ctx, url)
	if err != nil {
		t.Fatalf("testdb: %v", err)
	}
	if _, err := admin.Exec(ctx, "CREATE SCHEMA "+schema); err != nil {
		admin.Close()
		t.Fatalf("testdb: create schema: %v", err)
	}
	cfg, err := pgxpool.ParseConfig(url)
	if err != nil {
		t.Fatalf("testdb: %v", err)
	}
	cfg.ConnConfig.RuntimeParams["search_path"] = schema
	cfg.MaxConns = 8
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		t.Fatalf("testdb: %v", err)
	}
	t.Cleanup(func() {
		pool.Close()
		if _, err := admin.Exec(context.Background(), "DROP SCHEMA "+schema+" CASCADE"); err != nil {
			t.Logf("testdb: drop schema %s: %v", schema, err)
		}
		admin.Close()
	})
	if err := Apply(ctx, pool, Root()); err != nil {
		t.Fatalf("testdb: %v", err)
	}
	clock.Use(Epoch)
	return pool
}

// Apply runs every migration, then the reference seeds, on pool.
func Apply(ctx context.Context, pool *pgxpool.Pool, root string) error {
	migrations, err := filepath.Glob(filepath.Join(root, "db", "migrations", "*.sql"))
	if err != nil {
		return err
	}
	sort.Strings(migrations)
	files := append(migrations, filepath.Join(root, "db", "seed", "reference.sql"),
		filepath.Join(root, "db", "seed", "singletons.sql"))
	for _, path := range files {
		raw, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		// As deploy does (db/README.md): a migration that starts with -- relay:no-transaction runs
		// statement by statement, outside a transaction (CREATE INDEX CONCURRENTLY needs that).
		text := string(raw)
		stmts := []string{text}
		if strings.HasPrefix(text, "-- relay:no-transaction") {
			stmts = strings.Split(text, ";\n")
		}
		for _, stmt := range stmts {
			if strings.TrimSpace(stripComments(stmt)) == "" {
				continue
			}
			if _, err := pool.Exec(ctx, stmt); err != nil {
				return fmt.Errorf("%s: %w", filepath.Base(path), err)
			}
		}
	}
	return nil
}

func randomHex(n int) string {
	b := make([]byte, n)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return hex.EncodeToString(b)
}

// stripComments drops -- comment lines, to tell an empty statement from a real one.
func stripComments(stmt string) string {
	var b strings.Builder
	for _, line := range strings.Split(stmt, "\n") {
		if !strings.HasPrefix(strings.TrimSpace(line), "--") {
			b.WriteString(line)
			b.WriteByte('\n')
		}
	}
	return b.String()
}
