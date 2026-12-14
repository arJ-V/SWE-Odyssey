// Command relay-audit-export ships tenants' audit trails to their SIEMs (ADR 0013) while it holds
// the audit_export lease (ADR 0010). Run two: the standby takes the lease within seconds of the
// holder stopping and continues from each sink's acknowledged seq.
//
//	RELAY_INSTANCE           this process (audit-export-1, audit-export-2)
//	RELAY_AUDIT_EXPORT_BATCH entries per batch (default 200)
package main

import (
	"context"
	"log"
	"os"
	"os/signal"
	"strconv"
	"syscall"
	"time"

	"relaybox.invalid/relay/internal/auditexport"
	"relaybox.invalid/relay/internal/delivery"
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
		instance = "audit-export-1"
	}
	log.SetPrefix(instance + " ")
	pool, err := store.Open(ctx, "relay-audit-export "+instance, 4)
	if err != nil {
		log.Fatal(err)
	}
	defer pool.Close()
	if err := clock.Start(ctx, pool); err != nil {
		log.Fatal(err)
	}
	metrics.ServeFromEnv(ctx, "relay-audit-export")
	batch, _ := strconv.Atoi(os.Getenv("RELAY_AUDIT_EXPORT_BATCH"))
	lease := &singleton.Lease{Name: "audit_export", Instance: instance}
	go lease.Keep(ctx, pool)
	x := &auditexport.Exporter{Pool: pool, Sender: delivery.NewSender(), Instance: instance, Batch: batch, Logf: log.Printf}
	log.Printf("relay-audit-export %s: shipping while holding the audit_export lease", instance)
	x.Run(ctx, lease, time.Second)
}
