// Package ops holds the `go` steps of the ops ledger (ADR 0009). A step file
// deploy/ops/NNNN_<name>.yaml with `kind: go` names an op registered here; `relayctl deploy
// --component ops` runs it once, through the relay-ops binary (cmd/relay-ops), as the deploying
// identity, and records it in ops_applied. `relayctl verify` (C9-ops) rejects a step that names an
// op that is not registered.
package ops

import (
	"context"
	"fmt"
	"sort"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/nats-io/nats.go"
)

// Env is what an op works with.
type Env struct {
	Pool *pgxpool.Pool
	NATS *nats.Conn
	Args map[string]string // the step file's args
	Logf func(format string, args ...any)
}

// Op is one registered live change.
type Op func(ctx context.Context, env Env) error

var registry = map[string]Op{}

// Register adds an op; each name once.
func Register(name string, op Op) {
	if _, dup := registry[name]; dup {
		panic(fmt.Sprintf("ops: %s registered twice", name))
	}
	registry[name] = op
}

// Lookup finds a registered op.
func Lookup(name string) (Op, bool) {
	op, ok := registry[name]
	return op, ok
}

// Names lists the registered ops.
func Names() []string {
	var names []string
	for name := range registry {
		names = append(names, name)
	}
	sort.Strings(names)
	return names
}
