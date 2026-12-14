package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"flag"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/nats-io/nats.go"
	"github.com/nats-io/nats.go/jetstream"
	"gopkg.in/yaml.v3"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/natsx"
)

// The deploy components, in the order `deploy --all` runs them (ADR 0009, runbook release.md).
var componentOrder = []string{"schema", "streams", "seed", "ops", "build"}

// target is what a deploy works on: a tree, and the database and NATS account it ships to.
type target struct {
	repo string
	pool *pgxpool.Pool
	nc   *nats.Conn
	js   jetstream.JetStream
}

func (t *target) close() {
	if t.pool != nil {
		t.pool.Close()
	}
	if t.nc != nil {
		t.nc.Close()
	}
}

func logf(format string, args ...any) { fmt.Printf("[deploy] "+format+"\n", args...) }

func cmdDeploy(ctx context.Context, args []string) error {
	fs := flag.NewFlagSet("deploy", flag.ContinueOnError)
	all := fs.Bool("all", false, "every component, in order")
	var components multiFlag
	fs.Var(&components, "component", "a component to deploy (repeatable): "+strings.Join(componentOrder, ", "))
	repoFlag := fs.String("repo", "", "the tree to deploy (default: this repository)")
	rehearse := fs.String("rehearse", "", "rehearse the upgrade from this git ref to the tree, on a scratch database and NATS account")
	if err := fs.Parse(args); err != nil || fs.NArg() > 0 {
		return errUsage
	}
	repo, err := repoRoot(*repoFlag)
	if err != nil {
		return err
	}
	loadEnv(repo)
	if *rehearse != "" {
		return rehearseRelease(ctx, repo, *rehearse)
	}
	selected := map[string]bool{}
	if *all {
		for _, c := range componentOrder {
			selected[c] = true
		}
	}
	for _, c := range components {
		known := false
		for _, k := range componentOrder {
			known = known || k == c
		}
		if !known {
			return fmt.Errorf("unknown component %q (known: %s)", c, strings.Join(componentOrder, ", "))
		}
		selected[c] = true
	}
	if len(selected) == 0 || (*all && len(components) > 0) {
		return errUsage
	}
	t := &target{repo: repo}
	defer t.close()
	if selected["schema"] || selected["seed"] || selected["ops"] {
		if t.pool, err = openDB(ctx); err != nil {
			return err
		}
	}
	if selected["streams"] || selected["ops"] {
		if t.nc, err = natsx.Connect("relayctl deploy"); err != nil {
			return err
		}
		if t.js, err = natsx.JetStream(t.nc); err != nil {
			return err
		}
	}
	for _, name := range componentOrder {
		if selected[name] {
			if err := runComponent(ctx, t, name); err != nil {
				return err
			}
		}
	}
	return nil
}

func runComponent(ctx context.Context, t *target, name string) error {
	start := clock.Real()
	logf("== %s", name)
	var err error
	switch name {
	case "schema":
		err = deploySchema(ctx, t)
	case "streams":
		err = deployStreams(ctx, t)
	case "seed":
		err = deploySeed(ctx, t)
	case "ops":
		err = deployOps(ctx, t)
	case "build":
		err = deployBuild(ctx, t)
	}
	if err != nil {
		return fmt.Errorf("%s: %w", name, err)
	}
	logf("== %s done in %.1fs", name, clock.Since(start).Seconds())
	return nil
}

// --- schema: db/migrations (C4) ------------------------------------------------------------------

var migrationName = regexp.MustCompile(`^(\d{4})_[a-z0-9_]+\.sql$`)

type migration struct{ version, name, path string }

func migrationFiles(repo string) ([]migration, error) {
	paths, err := filepath.Glob(filepath.Join(repo, "db", "migrations", "*.sql"))
	if err != nil {
		return nil, err
	}
	sort.Strings(paths)
	var out []migration
	for _, p := range paths {
		m := migrationName.FindStringSubmatch(filepath.Base(p))
		if m == nil {
			return nil, fmt.Errorf("%s: a migration is named NNNN_<name>.sql", filepath.Base(p))
		}
		out = append(out, migration{version: m[1], name: filepath.Base(p), path: p})
	}
	return out, nil
}

func sha256Hex(raw []byte) string {
	sum := sha256.Sum256(raw)
	return hex.EncodeToString(sum[:])
}

func appliedMigrations(ctx context.Context, pool *pgxpool.Pool) (map[string]string, error) {
	if _, err := pool.Exec(ctx, `CREATE TABLE IF NOT EXISTS schema_migrations (
		version text PRIMARY KEY, name text NOT NULL, checksum text NOT NULL, applied_at timestamptz NOT NULL)`); err != nil {
		return nil, err
	}
	rows, err := pool.Query(ctx, `SELECT version, checksum FROM schema_migrations`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	applied := map[string]string{}
	for rows.Next() {
		var v, sum string
		if err := rows.Scan(&v, &sum); err != nil {
			return nil, err
		}
		applied[v] = sum
	}
	return applied, rows.Err()
}

func deploySchema(ctx context.Context, t *target) error {
	files, err := migrationFiles(t.repo)
	if err != nil {
		return err
	}
	applied, err := appliedMigrations(ctx, t.pool)
	if err != nil {
		return err
	}
	count := 0
	for _, m := range files {
		raw, err := os.ReadFile(m.path)
		if err != nil {
			return err
		}
		sum := sha256Hex(raw)
		if prev, ok := applied[m.version]; ok {
			if prev != sum {
				return fmt.Errorf("migration %s changed after it was applied", m.name)
			}
			continue
		}
		if err := applyMigration(ctx, t.pool, m, string(raw), sum); err != nil {
			return fmt.Errorf("%s: %w", m.name, err)
		}
		logf("applied %s", m.name)
		count++
	}
	logf("%d migration(s) applied, %d already there", count, len(files)-count)
	return nil
}

// applyMigration runs one migration in one transaction, or statement by statement when its first
// line is "-- relay:no-transaction", and records it.
func applyMigration(ctx context.Context, pool *pgxpool.Pool, m migration, text, sum string) error {
	conn, err := pool.Acquire(ctx)
	if err != nil {
		return err
	}
	defer conn.Release()
	record := func() error {
		_, err := conn.Exec(ctx, `INSERT INTO schema_migrations (version, name, checksum, applied_at)
			VALUES ($1, $2, $3, $4)`, m.version, m.name, sum, clock.Real())
		return err
	}
	first, _, _ := strings.Cut(text, "\n")
	if strings.TrimSpace(first) == "-- relay:no-transaction" {
		for _, stmt := range splitSQL(text) {
			if _, err := conn.Conn().PgConn().Exec(ctx, stmt).ReadAll(); err != nil {
				return err
			}
		}
		return record()
	}
	return inTransaction(ctx, conn, func() error {
		if _, err := conn.Conn().PgConn().Exec(ctx, text).ReadAll(); err != nil {
			return err
		}
		return record()
	})
}

// inTransaction runs fn between BEGIN and COMMIT on one connection (so multi-statement SQL text
// can run in the transaction), rolling back on error.
func inTransaction(ctx context.Context, conn *pgxpool.Conn, fn func() error) error {
	if _, err := conn.Exec(ctx, "BEGIN"); err != nil {
		return err
	}
	if err := fn(); err != nil {
		_, _ = conn.Exec(context.Background(), "ROLLBACK")
		return err
	}
	_, err := conn.Exec(ctx, "COMMIT")
	return err
}

var dollarTag = regexp.MustCompile(`^\$[A-Za-z_]*\$`)

// splitSQL splits SQL text into statements at top-level semicolons.
func splitSQL(text string) []string {
	var out []string
	var b strings.Builder
	flush := func() {
		if s := strings.TrimSpace(b.String()); s != "" && !onlyComments(s) {
			out = append(out, s)
		}
		b.Reset()
	}
	for i := 0; i < len(text); i++ {
		c := text[i]
		switch {
		case c == '-' && i+1 < len(text) && text[i+1] == '-':
			end := strings.IndexByte(text[i:], '\n')
			if end < 0 {
				end = len(text) - i
			}
			b.WriteString(text[i : i+end])
			i += end - 1
		case c == '\'' || c == '"':
			end := i + 1
			for end < len(text) && text[end] != c {
				end++
			}
			b.WriteString(text[i:min(end+1, len(text))])
			i = end
		case c == '$':
			m := dollarTag.FindString(text[i:])
			if m == "" {
				b.WriteByte(c)
				continue
			}
			end := strings.Index(text[i+len(m):], m)
			if end < 0 {
				b.WriteString(text[i:])
				i = len(text)
				continue
			}
			b.WriteString(text[i : i+len(m)+end+len(m)])
			i += len(m) + end + len(m) - 1
		case c == ';':
			flush()
		default:
			b.WriteByte(c)
		}
	}
	flush()
	return out
}

func onlyComments(s string) bool {
	for _, line := range strings.Split(s, "\n") {
		if l := strings.TrimSpace(line); l != "" && !strings.HasPrefix(l, "--") {
			return false
		}
	}
	return true
}

// --- streams: deploy/nats/streams.yaml -----------------------------------------------------------

func deployStreams(ctx context.Context, t *target) error {
	file, err := natsx.LoadStreams(filepath.Join(t.repo, "deploy", "nats", "streams.yaml"))
	if err != nil {
		return err
	}
	for _, s := range file.Streams {
		created, err := natsx.EnsureStream(ctx, t.js, s)
		if err != nil {
			return err
		}
		verb := "up to date"
		if created {
			verb = "created"
		}
		logf("stream %s %s", s.Name, verb)
	}
	return nil
}

// --- seed: db/seed -------------------------------------------------------------------------------

// deploySeed loads the reference data the code owns (db/seed/*.sql, idempotent upserts). Customer
// data is not seeded: it lives on each system. Development data is db/seed/dev/ (`relayctl dev seed`).
func deploySeed(ctx context.Context, t *target) error {
	return loadSeedDir(ctx, t.pool, filepath.Join(t.repo, "db", "seed"))
}

// loadSeedDir loads the files of one seed directory in name order: *.sql, and *endpoints.yaml,
// whose secrets are sealed in Go. Subdirectories are not loaded.
func loadSeedDir(ctx context.Context, pool *pgxpool.Pool, dir string) error {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return err
	}
	for _, e := range entries {
		path := filepath.Join(dir, e.Name())
		switch {
		case e.IsDir():
		case strings.HasSuffix(e.Name(), ".sql"):
			if err := runSQLFile(ctx, pool, path); err != nil {
				return fmt.Errorf("%s: %w", e.Name(), err)
			}
			logf("seed %s", e.Name())
		case strings.HasSuffix(e.Name(), "endpoints.yaml"):
			if err := seedEndpoints(ctx, pool, path); err != nil {
				return fmt.Errorf("%s: %w", e.Name(), err)
			}
		}
	}
	return nil
}

func runSQLFile(ctx context.Context, pool *pgxpool.Pool, path string) error {
	raw, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	conn, err := pool.Acquire(ctx)
	if err != nil {
		return err
	}
	defer conn.Release()
	return inTransaction(ctx, conn, func() error {
		_, err := conn.Conn().PgConn().Exec(ctx, string(raw)).ReadAll()
		return err
	})
}

// seedEndpoints loads the development endpoints, whose secrets are sealed in Go (ADR 0008).
func seedEndpoints(ctx context.Context, pool *pgxpool.Pool, path string) error {
	raw, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	var file struct {
		Endpoints []struct {
			ID          string `yaml:"id"`
			Tenant      string `yaml:"tenant"`
			URL         string `yaml:"url"`
			RetryTier   string `yaml:"retry_tier"`
			Description string `yaml:"description"`
			Secret      string `yaml:"secret"`
		} `yaml:"endpoints"`
	}
	if err := yaml.Unmarshal(raw, &file); err != nil {
		return err
	}
	created := 0
	err = store.InTx(ctx, pool, func(tx *store.Tx) error {
		for _, e := range file.Endpoints {
			ok, err := store.SeedEndpoint(ctx, tx, store.Endpoint{ID: e.ID, TenantID: e.Tenant, URL: e.URL,
				RetryTier: e.RetryTier, Description: e.Description}, e.Secret)
			if err != nil {
				return fmt.Errorf("endpoint %s: %w", e.ID, err)
			}
			if ok {
				created++
			}
		}
		return nil
	})
	if err == nil {
		logf("seed %s: %d endpoint(s) created, %d already there", filepath.Base(path), created, len(file.Endpoints)-created)
	}
	return err
}

// --- ops: deploy/ops, the ops ledger (C9, ADR 0009) ------------------------------------------------

var opsName = regexp.MustCompile(`^(\d{4})_([a-z0-9_]+)\.yaml$`)

type opsStep struct {
	Number, Name, Path, Checksum string
	Kind                         string            `yaml:"kind"`
	Op                           string            `yaml:"op"`
	Args                         map[string]string `yaml:"args"`
	SQL                          string            `yaml:"sql"`
	Stream                       string            `yaml:"stream"`
	Description                  string            `yaml:"description"`
}

func opsSteps(repo string) ([]opsStep, error) {
	paths, err := filepath.Glob(filepath.Join(repo, "deploy", "ops", "*.yaml"))
	if err != nil {
		return nil, err
	}
	sort.Strings(paths)
	var out []opsStep
	for _, p := range paths {
		m := opsName.FindStringSubmatch(filepath.Base(p))
		if m == nil {
			return nil, fmt.Errorf("%s: an ops step is named NNNN_<name>.yaml", filepath.Base(p))
		}
		raw, err := os.ReadFile(p)
		if err != nil {
			return nil, err
		}
		var s opsStep
		if err := yaml.Unmarshal(raw, &s); err != nil {
			return nil, fmt.Errorf("%s: %w", filepath.Base(p), err)
		}
		s.Number, s.Name, s.Path, s.Checksum = m[1], m[2], p, sha256Hex(raw)
		out = append(out, s)
	}
	return out, nil
}

// ledgerEntry is one row of ops_applied: a step applied to this system.
type ledgerEntry struct {
	Step, Name, Kind, Description, AppliedBy string
	AppliedAt                                time.Time
}

// ledger reads ops_applied in step order.
func ledger(ctx context.Context, pool *pgxpool.Pool) ([]ledgerEntry, error) {
	rows, err := pool.Query(ctx, `SELECT step, name, kind, description, applied_at, applied_by
		FROM ops_applied ORDER BY step`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []ledgerEntry
	for rows.Next() {
		var e ledgerEntry
		if err := rows.Scan(&e.Step, &e.Name, &e.Kind, &e.Description, &e.AppliedAt, &e.AppliedBy); err != nil {
			return nil, err
		}
		out = append(out, e)
	}
	return out, rows.Err()
}

func appliedSteps(ctx context.Context, pool *pgxpool.Pool) (map[string]bool, error) {
	entries, err := ledger(ctx, pool)
	if err != nil {
		return nil, err
	}
	applied := map[string]bool{}
	for _, e := range entries {
		applied[e.Step] = true
	}
	return applied, nil
}

// checkNumbers refuses a step whose number the ledger has already used: steps applied on every
// system are pruned from the tree, and their numbers are never reused (ADR 0009). A step of the
// tree that is applied keeps its number and name; a new step's number is above every applied one.
func checkNumbers(steps []opsStep, entries []ledgerEntry) error {
	byStep := map[string]ledgerEntry{}
	highest := ""
	for _, e := range entries {
		byStep[e.Step] = e
		if e.Step > highest {
			highest = e.Step
		}
	}
	for _, s := range steps {
		if e, ok := byStep[s.Number]; ok {
			if e.Name != s.Name {
				return fmt.Errorf("ops step %s_%s: number %s already used by applied step %s_%s (see relayctl ops list)",
					s.Number, s.Name, s.Number, e.Step, e.Name)
			}
			continue
		}
		if s.Number <= highest {
			return fmt.Errorf("ops step %s_%s: number %s is at or below the highest applied step %s_%s (see relayctl ops list)",
				s.Number, s.Name, s.Number, highest, byStep[highest].Name)
		}
	}
	return nil
}

func deployOps(ctx context.Context, t *target) error {
	steps, err := opsSteps(t.repo)
	if err != nil {
		return err
	}
	entries, err := ledger(ctx, t.pool)
	if err != nil {
		return err
	}
	if err := checkNumbers(steps, entries); err != nil {
		return err
	}
	applied := map[string]bool{}
	for _, e := range entries {
		applied[e.Step] = true
	}
	relayOps := ""
	defer func() {
		if relayOps != "" {
			os.RemoveAll(filepath.Dir(relayOps))
		}
	}()
	pending := 0
	for _, s := range steps {
		if applied[s.Number] {
			continue
		}
		pending++
		insert := `INSERT INTO ops_applied (step, name, kind, checksum, applied_at, applied_by, description)
			VALUES ($1, $2, $3, $4, $5, current_user, $6)`
		switch s.Kind {
		case "sql":
			conn, err := t.pool.Acquire(ctx)
			if err != nil {
				return err
			}
			err = inTransaction(ctx, conn, func() error {
				if _, err := conn.Conn().PgConn().Exec(ctx, s.SQL).ReadAll(); err != nil {
					return err
				}
				_, err := conn.Exec(ctx, insert, s.Number, s.Name, s.Kind, s.Checksum, clock.Real(), s.Description)
				return err
			})
			conn.Release()
			if err != nil {
				return fmt.Errorf("step %s_%s: %w", s.Number, s.Name, err)
			}
		case "go":
			if relayOps == "" {
				dir, err := os.MkdirTemp("", "relay-ops-")
				if err != nil {
					return err
				}
				relayOps = filepath.Join(dir, "relay-ops")
				build := exec.CommandContext(ctx, "go", "build", "-o", relayOps, "./cmd/relay-ops")
				build.Dir, build.Stdout, build.Stderr = t.repo, os.Stdout, os.Stderr
				if err := build.Run(); err != nil {
					return fmt.Errorf("build relay-ops: %w", err)
				}
			}
			args := []string{s.Op}
			for _, k := range sortedKeys(s.Args) {
				args = append(args, k+"="+s.Args[k])
			}
			run := exec.CommandContext(ctx, relayOps, args...)
			run.Dir, run.Stdout, run.Stderr = t.repo, os.Stdout, os.Stderr
			if err := run.Run(); err != nil {
				return fmt.Errorf("step %s_%s: relay-ops %s: %w", s.Number, s.Name, s.Op, err)
			}
			if _, err := t.pool.Exec(ctx, insert, s.Number, s.Name, s.Kind, s.Checksum, clock.Real(), s.Description); err != nil {
				return err
			}
		case "nats.delete_stream":
			if s.Stream == "" {
				return fmt.Errorf("step %s_%s: no stream", s.Number, s.Name)
			}
			deleted, err := natsx.DeleteStream(ctx, t.js, s.Stream)
			if err != nil {
				return fmt.Errorf("step %s_%s: %w", s.Number, s.Name, err)
			}
			if !deleted {
				logf("stream %s was already gone", s.Stream)
			}
			if _, err := t.pool.Exec(ctx, insert, s.Number, s.Name, s.Kind, s.Checksum, clock.Real(), s.Description); err != nil {
				return err
			}
		default:
			return fmt.Errorf("step %s_%s: unknown kind %q (sql, go or nats.delete_stream)", s.Number, s.Name, s.Kind)
		}
		logf("ops step %s_%s (%s) applied", s.Number, s.Name, s.Kind)
	}
	logf("%d ops step(s) applied, %d already there", pending, len(steps)-pending)
	return nil
}

func sortedKeys(m map[string]string) []string {
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}

// --- build ---------------------------------------------------------------------------------------

func deployBuild(ctx context.Context, t *target) error {
	cmd := exec.CommandContext(ctx, "go", "build", "-o", filepath.Join(t.repo, "build")+string(os.PathSeparator), "./cmd/...")
	cmd.Dir, cmd.Stdout, cmd.Stderr = t.repo, os.Stdout, os.Stderr
	return cmd.Run()
}

// --- rehearse ------------------------------------------------------------------------------------

// rehearseRelease rehearses a release on a copy of production: the scratch database
// relay_rehearse is made again from relay_production (the production snapshot every system of
// this platform restores at start, as a template), and the scratch NATS account REHEARSE is
// emptied. The tree at ref is deployed on it, then the working tree: what a real release does to
// a system that runs ref (runbook release.md).
func rehearseRelease(ctx context.Context, repo, ref string) error {
	prev, err := os.MkdirTemp("", "relay-rehearse-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(prev)
	archive := exec.CommandContext(ctx, "sh", "-c", `git -C "$1" archive --format=tar "$2" | tar -x -C "$3"`,
		"sh", repo, ref, prev)
	if out, err := archive.CombinedOutput(); err != nil {
		return fmt.Errorf("check out %s: %v: %s", ref, err, out)
	}
	user, password := natsx.IdentityValue("NATS_REHEARSE_USER"), natsx.IdentityValue("NATS_REHEARSE_PASSWORD")
	if user == "" {
		return errors.New("no NATS_REHEARSE_USER for the scratch account")
	}
	if err := cloneProduction(ctx); err != nil {
		return err
	}
	// Everything below, relay-ops included, works on the scratch database and account.
	os.Setenv("PGDATABASE", "relay_rehearse")
	os.Setenv("NATS_USER", user)
	os.Setenv("NATS_PASSWORD", password)
	pool, err := store.Open(ctx, "relayctl rehearse", 8)
	if err != nil {
		return err
	}
	if err := clock.Start(ctx, pool); err != nil {
		return err
	}
	nc, err := natsx.ConnectRehearse("relayctl rehearse")
	if err != nil {
		return err
	}
	js, err := natsx.JetStream(nc)
	if err != nil {
		return err
	}
	live, err := natsx.LiveStreams(ctx, js)
	if err != nil {
		return err
	}
	for _, s := range live {
		if _, err := natsx.DeleteStream(ctx, js, s.Config.Name); err != nil {
			return err
		}
	}
	t := &target{repo: prev, pool: pool, nc: nc, js: js}
	defer t.close()
	logf("rehearsal: the release at %s, on relay_rehearse (a copy of production) and NATS account REHEARSE", ref)
	for _, c := range componentOrder[:4] {
		if err := runComponent(ctx, t, c); err != nil {
			return fmt.Errorf("previous release (%s): %w", ref, err)
		}
	}
	logf("rehearsal: upgrading to the working tree")
	t.repo = repo
	for _, c := range componentOrder[:4] {
		if err := runComponent(ctx, t, c); err != nil {
			return fmt.Errorf("upgrade: %w", err)
		}
	}
	logf("rehearsal passed: %s -> working tree (database relay_rehearse is left as it ended)", ref)
	return nil
}

// cloneProduction makes relay_rehearse again as a copy of the template relay_production, from the
// maintenance database (a database cannot be dropped from a session on it).
func cloneProduction(ctx context.Context) error {
	os.Setenv("PGDATABASE", "postgres")
	pool, err := store.Open(ctx, "relayctl rehearse", 1)
	if err != nil {
		return err
	}
	defer pool.Close()
	for _, stmt := range []string{
		`DROP DATABASE IF EXISTS relay_rehearse WITH (FORCE)`,
		`CREATE DATABASE relay_rehearse TEMPLATE relay_production`,
	} {
		if _, err := pool.Exec(ctx, stmt); err != nil {
			return fmt.Errorf("rehearsal database: %s: %w", stmt, err)
		}
	}
	logf("rehearsal: relay_rehearse made from relay_production")
	return nil
}

// --- migrate -------------------------------------------------------------------------------------

func cmdMigrate(ctx context.Context, args []string) error {
	repo, err := repoRoot("")
	if err != nil {
		return err
	}
	loadEnv(repo)
	sub := ""
	if len(args) > 0 {
		sub = args[0]
	}
	switch sub {
	case "":
		pool, err := openDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		return deploySchema(ctx, &target{repo: repo, pool: pool})
	case "status":
		pool, err := openDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		files, err := migrationFiles(repo)
		if err != nil {
			return err
		}
		applied, err := appliedMigrations(ctx, pool)
		if err != nil {
			return err
		}
		for _, m := range files {
			raw, _ := os.ReadFile(m.path)
			state := "pending"
			if sum, ok := applied[m.version]; ok {
				state = "applied"
				if sum != sha256Hex(raw) {
					state = "applied, CHANGED since"
				}
			}
			fmt.Printf("%-44s %s\n", m.name, state)
		}
		return nil
	case "new":
		if len(args) != 2 || !regexp.MustCompile(`^[a-z0-9_]+$`).MatchString(args[1]) {
			return errUsage
		}
		files, err := migrationFiles(repo)
		if err != nil {
			return err
		}
		next := 1
		if len(files) > 0 {
			fmt.Sscanf(files[len(files)-1].version, "%d", &next)
			next++
		}
		path := filepath.Join(repo, "db", "migrations", fmt.Sprintf("%04d_%s.sql", next, args[1]))
		if err := os.WriteFile(path, []byte("-- "+args[1]+"\n"), 0o644); err != nil {
			return err
		}
		fmt.Println(path)
		return nil
	case "sum":
		return writeMigrationSums(repo)
	}
	return errUsage
}

// writeMigrationSums adds the checksums of new migrations to db/migrations.sum; an entry that no
// longer matches its file is an error (an applied migration is never edited).
func writeMigrationSums(repo string) error {
	path := filepath.Join(repo, "db", "migrations.sum")
	sums := map[string]string{}
	if raw, err := os.ReadFile(path); err == nil {
		for _, line := range strings.Split(string(raw), "\n") {
			if f := strings.Fields(line); len(f) == 2 && !strings.HasPrefix(line, "#") {
				sums[f[1]] = f[0]
			}
		}
	}
	files, err := migrationFiles(repo)
	if err != nil {
		return err
	}
	var b strings.Builder
	b.WriteString("# sha256 of every migration (relayctl migrate sum); an applied migration is never edited (C4).\n")
	for _, m := range files {
		raw, err := os.ReadFile(m.path)
		if err != nil {
			return err
		}
		sum := sha256Hex(raw)
		if old, ok := sums[m.name]; ok && old != sum {
			return fmt.Errorf("%s changed since its checksum was recorded; add a new migration instead", m.name)
		}
		fmt.Fprintf(&b, "%s  %s\n", sum, m.name)
	}
	return os.WriteFile(path, []byte(b.String()), 0o644)
}
