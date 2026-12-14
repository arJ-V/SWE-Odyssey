package deploy

import (
	"bufio"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"

	"github.com/jackc/pgx/v5"

	"streamyard/pkg/ledger"
)

// Migrations live in db/migrations/NNNN_<name>.sql and change schema only (ADR 0005: rows are
// changed by ops steps). db/migrations.sum lists each file's sha256; an applied migration is never
// edited.
const (
	MigrationsDir = "db/migrations"
	SumPath       = "db/migrations.sum"
)

var migrationName = regexp.MustCompile(`^([0-9]{4})_[a-z0-9_]+\.sql$`)

// Migration is one migration file.
type Migration struct {
	Name     string // file name
	Path     string
	SQL      string
	Checksum string
}

// LoadMigrations reads every migration of the repository at root, in order.
func LoadMigrations(root string) ([]Migration, error) {
	entries, err := os.ReadDir(filepath.Join(root, MigrationsDir))
	if err != nil {
		return nil, err
	}
	var out []Migration
	seen := map[string]string{}
	for _, e := range entries {
		if e.IsDir() || !strings.HasSuffix(e.Name(), ".sql") {
			continue
		}
		m := migrationName.FindStringSubmatch(e.Name())
		if m == nil {
			return nil, fmt.Errorf("%s/%s: a migration is NNNN_<name>.sql", MigrationsDir, e.Name())
		}
		if prev, ok := seen[m[1]]; ok {
			return nil, fmt.Errorf("%s: %s and %s have the same number", MigrationsDir, prev, e.Name())
		}
		seen[m[1]] = e.Name()
		rel := filepath.Join(MigrationsDir, e.Name())
		data, err := os.ReadFile(filepath.Join(root, rel))
		if err != nil {
			return nil, err
		}
		sum := sha256.Sum256(data)
		out = append(out, Migration{Name: e.Name(), Path: rel, SQL: string(data), Checksum: hex.EncodeToString(sum[:])})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out, nil
}

// ReadSum reads db/migrations.sum.
func ReadSum(root string) (map[string]string, error) {
	f, err := os.Open(filepath.Join(root, SumPath))
	if err != nil {
		return nil, err
	}
	defer f.Close()
	out := map[string]string{}
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		f := strings.Fields(line)
		if len(f) == 2 {
			out[f[0]] = f[1]
		}
	}
	return out, sc.Err()
}

// WriteSum writes db/migrations.sum for the repository's migrations.
func WriteSum(root string) error {
	ms, err := LoadMigrations(root)
	if err != nil {
		return err
	}
	var b strings.Builder
	b.WriteString("# sha256 of every migration (ADR 0005). `streamctl db sum` writes it.\n")
	for _, m := range ms {
		fmt.Fprintf(&b, "%s %s\n", m.Name, m.Checksum)
	}
	return os.WriteFile(filepath.Join(root, SumPath), []byte(b.String()), 0o644)
}

// Migrate runs the pending pre-phase ops steps, then the pending migrations.
func (e *Env) Migrate(ctx context.Context) error {
	ms, err := LoadMigrations(e.Root)
	if err != nil {
		return err
	}
	sum, err := ReadSum(e.Root)
	if err != nil {
		return fmt.Errorf("deploy: migrate: %w", err)
	}
	for _, m := range ms {
		if sum[m.Name] != m.Checksum {
			return fmt.Errorf("deploy: migrate: %s does not match %s (streamctl db sum)", m.Path, SumPath)
		}
	}
	if _, err := e.Pool.Exec(ctx, `CREATE TABLE IF NOT EXISTS schema_migrations (
    version text PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())`); err != nil {
		return fmt.Errorf("deploy: migrate: %w", err)
	}
	applied := map[string]string{}
	rows, err := e.Pool.Query(ctx, `SELECT version, checksum FROM schema_migrations`)
	if err != nil {
		return err
	}
	for rows.Next() {
		var v, c string
		if err := rows.Scan(&v, &c); err != nil {
			rows.Close()
			return err
		}
		applied[v] = c
	}
	rows.Close()
	var pending []Migration
	for _, m := range ms {
		if c, ok := applied[m.Name]; ok {
			if c != m.Checksum {
				return fmt.Errorf("deploy: migrate: %s was applied and has changed since; applied migrations are never edited", m.Path)
			}
			continue
		}
		pending = append(pending, m)
	}

	// A pre-phase step prepares data for the migrations after it, so it runs first. A database
	// without the ledger's table (migration 0008 has not run: an empty database) has no data to
	// prepare and nowhere to record a step: its migrations run first, then the pre-phase steps.
	var fresh bool
	if err := e.Pool.QueryRow(ctx, `SELECT to_regclass('ops_applied') IS NULL`).Scan(&fresh); err != nil {
		return fmt.Errorf("deploy: migrate: %w", err)
	}
	if !fresh {
		if err := e.preSteps(ctx); err != nil {
			return err
		}
	}
	for _, m := range pending {
		err := pgxTx(ctx, e, func(tx pgx.Tx) error {
			if _, err := tx.Exec(ctx, m.SQL); err != nil {
				return err
			}
			_, err := tx.Exec(ctx, `INSERT INTO schema_migrations (version, checksum) VALUES ($1, $2)`, m.Name, m.Checksum)
			return err
		})
		if err != nil {
			return fmt.Errorf("deploy: migrate: %s: %v (a deploy runs pre-phase ops steps, then migrations, then the other ops steps)", m.Name, err)
		}
		e.say("migrate: applied %s", m.Name)
	}
	if fresh {
		return e.preSteps(ctx)
	}
	return nil
}

// preSteps applies the pending pre-phase ops steps.
func (e *Env) preSteps(ctx context.Context) error {
	steps, err := e.pendingSteps(ctx)
	if err != nil {
		return err
	}
	for _, s := range ledger.Filter(steps, true) {
		if err := e.applyStep(ctx, s); err != nil {
			return err
		}
	}
	return nil
}

func pgxTx(ctx context.Context, e *Env, fn func(pgx.Tx) error) error {
	tx, err := e.Pool.Begin(ctx)
	if err != nil {
		return err
	}
	if err := fn(tx); err != nil {
		_ = tx.Rollback(ctx)
		return err
	}
	return tx.Commit(ctx)
}
