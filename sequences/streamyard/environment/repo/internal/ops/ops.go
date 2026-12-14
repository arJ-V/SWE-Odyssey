// Package ops holds the registered operations that `go` ops steps run (ADR 0005): changes to live
// state that need code, not just SQL or an admin call. An operation runs once, as part of a
// deploy, through the tree's own sy-ops binary, with the deploy's identity.
//
// Register an operation in an init function of its own file; a step names it:
//
//	kind: go
//	op: reindex-dead-letters
//	description: ...
package ops

import (
	"context"
	"fmt"
	"io"
	"log/slog"
	"sort"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/codec"
	"streamyard/pkg/registry"
	"streamyard/pkg/stores"
)

// Env is what an operation gets.
type Env struct {
	Root     string
	Out      io.Writer
	Log      *slog.Logger
	Pool     *pgxpool.Pool
	Client   *kgo.Client
	Admin    *kadm.Client
	Registry *registry.Client
	Writers  *codec.Writers
	Dir      *stores.Directory
	Step     string // the ops step running it
}

// Func is an operation.
type Func func(ctx context.Context, env *Env, args []string) error

type op struct {
	desc string
	fn   Func
}

var registered = map[string]op{}

// Register registers an operation under a name.
func Register(name, desc string, fn Func) {
	if _, dup := registered[name]; dup {
		panic("ops: " + name + " registered twice")
	}
	registered[name] = op{desc, fn}
}

// Run runs a registered operation.
func Run(ctx context.Context, env *Env, name string, args []string) error {
	o, ok := registered[name]
	if !ok {
		return fmt.Errorf("ops: no operation %q (sy-ops list)", name)
	}
	return o.fn(ctx, env, args)
}

// List returns the registered operations with their descriptions.
func List() [][2]string {
	var out [][2]string
	for n, o := range registered {
		out = append(out, [2]string{n, o.desc})
	}
	sort.Slice(out, func(i, j int) bool { return out[i][0] < out[j][0] })
	return out
}
