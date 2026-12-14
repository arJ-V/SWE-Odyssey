// Command relay-worker sends deliveries (internal/worker) with RELAY_WORKER_GOROUTINES (4)
// goroutines.
package main

import (
	"context"
	"log"
	"os"
	"os/signal"
	"strconv"
	"syscall"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/internal/worker"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/metrics"
	"relaybox.invalid/relay/pkg/natsx"
)

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	instance := os.Getenv("RELAY_INSTANCE")
	log.SetPrefix(instance + " ")
	goroutines := 4
	if n, err := strconv.Atoi(os.Getenv("RELAY_WORKER_GOROUTINES")); err == nil && n > 0 {
		goroutines = n
	}
	pool, err := store.Open(ctx, "relay-worker "+instance, int32(2*goroutines+2))
	if err != nil {
		log.Fatal(err)
	}
	defer pool.Close()
	if err := clock.Start(ctx, pool); err != nil {
		log.Fatal(err)
	}
	metrics.ServeFromEnv(ctx, "relay-worker")
	nc, err := natsx.Connect("relay-worker " + instance)
	if err != nil {
		log.Fatal(err)
	}
	defer nc.Close()
	w, err := worker.New(pool, nc, goroutines)
	if err != nil {
		log.Fatal(err)
	}
	if err := w.Run(ctx); err != nil {
		log.Fatal(err)
	}
}
