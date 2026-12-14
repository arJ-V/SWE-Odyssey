// Command relay-ops runs one registered `go` op of the ops ledger (internal/ops):
//
//	relay-ops <op> [key=value ...]
//
// `relayctl deploy --component ops` builds it from the tree being deployed and runs it for each
// pending `kind: go` step, with the step's args; `relay-ops -list` lists the registered ops.
package main

import (
	"context"
	"fmt"
	"log"
	"os"
	"strings"

	"relaybox.invalid/relay/internal/ops"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/metrics"
	"relaybox.invalid/relay/pkg/natsx"
)

func main() {
	log.SetFlags(0)
	if len(os.Args) < 2 {
		log.Fatal("usage: relay-ops <op> [key=value ...] | relay-ops -list")
	}
	if os.Args[1] == "-list" {
		fmt.Println(strings.Join(ops.Names(), "\n"))
		return
	}
	op, ok := ops.Lookup(os.Args[1])
	if !ok {
		log.Fatalf("relay-ops: no op %q (registered: %s)", os.Args[1], strings.Join(ops.Names(), ", "))
	}
	args := map[string]string{}
	for _, a := range os.Args[2:] {
		k, v, ok := strings.Cut(a, "=")
		if !ok {
			log.Fatalf("relay-ops: argument %q is not key=value", a)
		}
		args[k] = v
	}
	ctx := context.Background()
	pool, err := store.Open(ctx, "relay-ops "+os.Args[1], 4)
	if err != nil {
		log.Fatal(err)
	}
	defer pool.Close()
	if err := clock.Start(ctx, pool); err != nil {
		log.Fatal(err)
	}
	metrics.ServeFromEnv(ctx, "relay-ops")
	nc, err := natsx.Connect("relay-ops " + os.Args[1])
	if err != nil {
		log.Fatal(err)
	}
	defer nc.Close()
	env := ops.Env{Pool: pool, NATS: nc, Args: args, Logf: log.Printf}
	if err := op(ctx, env); err != nil {
		log.Fatalf("relay-ops %s: %v", os.Args[1], err)
	}
}
