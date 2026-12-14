// Package deploy is `streamctl deploy`: it brings the deployed environment (or a sandbox) to the
// repository's state, component by component, idempotently (ADR 0005).
//
//	schemas   register the owned subjects' missing versions in order (check-schemas)
//	topics    create and align the topics this team owns (topics/topics.yaml); check the others
//	migrate   pending pre-phase ops steps, then pending migrations (db/migrations)
//	seed      reference data (db/seed/reference.sql)
//	ops       pending ops steps (deploy/ops), in number order
//	build     build every command into build/
//
// --all runs them in that order. A release is an upgrade of what is deployed: the previous
// release's state is the starting point, never an empty environment.
package deploy

import (
	"context"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/kafkax"
	"streamyard/pkg/pg"
	"streamyard/pkg/registry"
)

// Components in the order --all runs them.
var Components = []string{"schemas", "topics", "migrate", "seed", "ops", "build"}

// Team is the owner name of this team's topics.
const Team = "streaming-data"

// Env is what a deploy works with.
type Env struct {
	Root     string
	Out      io.Writer
	Pool     *pgxpool.Pool
	Admin    *kadm.Client
	Client   *kgo.Client
	Registry *registry.Client
}

// Open connects to the environment for the repository at root.
func Open(ctx context.Context, root string, out io.Writer) (*Env, error) {
	abs, err := filepath.Abs(root)
	if err != nil {
		return nil, err
	}
	pool, err := pg.Open(ctx, 4)
	if err != nil {
		return nil, err
	}
	cl, err := kafkax.NewClient(kafkax.ProducerOptions()...)
	if err != nil {
		pool.Close()
		return nil, err
	}
	reg, err := registry.FromEnv()
	if err != nil {
		pool.Close()
		cl.Close()
		return nil, err
	}
	return &Env{Root: abs, Out: out, Pool: pool, Admin: kadm.NewClient(cl), Client: cl, Registry: reg}, nil
}

// Close releases the connections.
func (e *Env) Close() {
	e.Client.Close()
	e.Pool.Close()
}

func (e *Env) say(format string, a ...any) {
	fmt.Fprintf(e.Out, "deploy: "+format+"\n", a...)
}

// Run runs components in the order given (--all: Components).
func (e *Env) Run(ctx context.Context, components []string) error {
	for _, c := range components {
		t0 := time.Now()
		var err error
		switch c {
		case "schemas":
			err = e.Schemas(ctx)
		case "topics":
			err = e.Topics(ctx)
		case "migrate":
			err = e.Migrate(ctx)
		case "seed":
			err = e.Seed(ctx)
		case "ops":
			err = e.Ops(ctx)
		case "build":
			err = e.Build(ctx)
		default:
			err = fmt.Errorf("deploy: unknown component %q (components: %s)", c, strings.Join(Components, ", "))
		}
		if err != nil {
			return err
		}
		e.say("%s done in %.1fs", c, time.Since(t0).Seconds())
	}
	return nil
}

// Schemas registers missing versions of the owned subjects.
func (e *Env) Schemas(ctx context.Context) error {
	return registry.CheckSchemas(ctx, e.Registry, e.Root, true, prefixed{e.Out, "deploy: "})
}

// Seed upserts the reference data.
func (e *Env) Seed(ctx context.Context) error {
	sql, err := os.ReadFile(filepath.Join(e.Root, "db", "seed", "reference.sql"))
	if err != nil {
		return err
	}
	if _, err := e.Pool.Exec(ctx, string(sql)); err != nil {
		return fmt.Errorf("deploy: seed: %w", err)
	}
	return nil
}

// Build builds every command of the repository into build/.
func (e *Env) Build(ctx context.Context) error {
	cmd := exec.CommandContext(ctx, "go", "build", "-o", "build/", "./cmd/...")
	cmd.Dir = e.Root
	cmd.Stdout, cmd.Stderr = e.Out, e.Out
	if err := cmd.Run(); err != nil {
		return fmt.Errorf("deploy: build: %w", err)
	}
	return nil
}

type prefixed struct {
	w      io.Writer
	prefix string
}

func (p prefixed) Write(b []byte) (int, error) {
	s := strings.TrimSuffix(string(b), "\n")
	for _, line := range strings.Split(s, "\n") {
		fmt.Fprintln(p.w, p.prefix+strings.TrimPrefix(line, p.prefix))
	}
	return len(b), nil
}
