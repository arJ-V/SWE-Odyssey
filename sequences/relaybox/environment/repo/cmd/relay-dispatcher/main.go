// Command relay-dispatcher runs the dispatcher's loops (internal/dispatch, ADR 0002, ADR 0010).
// Several processes may run at once (deploy/services.yaml sets the number); each has its own
// RELAY_INSTANCE.
package main

import (
	"context"
	"log"
	"os"
	"os/signal"
	"syscall"

	"relaybox.invalid/relay/internal/dispatch"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/metrics"
	"relaybox.invalid/relay/pkg/natsx"
)

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	cfg, err := dispatch.ConfigFromEnv()
	if err != nil {
		log.Fatal(err)
	}
	log.SetPrefix(cfg.Instance + " ")
	pool, err := store.Open(ctx, "relay-dispatcher "+cfg.Instance, 16)
	if err != nil {
		log.Fatal(err)
	}
	defer pool.Close()
	if err := clock.Start(ctx, pool); err != nil {
		log.Fatal(err)
	}
	nc, err := natsx.Connect("relay-dispatcher " + cfg.Instance)
	if err != nil {
		log.Fatal(err)
	}
	defer nc.Close()
	metrics.ServeFromEnv(ctx, "relay-dispatcher")
	d, err := dispatch.New(cfg, pool, nc)
	if err != nil {
		log.Fatal(err)
	}
	if err := d.Run(ctx); err != nil {
		log.Fatal(err)
	}
}
