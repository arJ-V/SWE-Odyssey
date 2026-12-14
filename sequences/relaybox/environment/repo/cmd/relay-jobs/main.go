// Command relay-jobs runs replay jobs (ADR 0016) and housekeeping (expired idempotency rows) while it
// holds the replay_jobs lease (ADR 0010).
// Run two for failover: the standby takes the lease within seconds of the holder stopping and
// resumes the job where its items end.
//
//	RELAY_INSTANCE       this process (jobs-1, jobs-2)
//	RELAY_REPLAY_RATE    sends per second per job (default 20)
package main

import (
	"context"
	"log"
	"os"
	"os/signal"
	"strconv"
	"syscall"
	"time"

	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/internal/housekeeping"
	"relaybox.invalid/relay/internal/replayjobs"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/metrics"
	"relaybox.invalid/relay/pkg/singleton"
)

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	instance := os.Getenv("RELAY_INSTANCE")
	if instance == "" {
		instance = "jobs-1"
	}
	log.SetPrefix(instance + " ")
	pool, err := store.Open(ctx, "relay-jobs "+instance, 4)
	if err != nil {
		log.Fatal(err)
	}
	defer pool.Close()
	if err := clock.Start(ctx, pool); err != nil {
		log.Fatal(err)
	}
	metrics.ServeFromEnv(ctx, "relay-jobs")
	rate, _ := strconv.ParseFloat(os.Getenv("RELAY_REPLAY_RATE"), 64)
	lease := &singleton.Lease{Name: "replay_jobs", Instance: instance}
	go lease.Keep(ctx, pool)
	runner := &replayjobs.Runner{Pool: pool, Sender: delivery.NewSender(), Instance: instance, Rate: rate,
		Logf: log.Printf}
	go housekeeping.Run(ctx, pool, lease.Held, time.Minute, log.Printf)
	log.Printf("relay-jobs %s: running replay jobs while holding the replay_jobs lease", instance)
	if err := runner.Run(ctx, lease, 2*time.Second); err != nil {
		log.Fatal(err)
	}
}
