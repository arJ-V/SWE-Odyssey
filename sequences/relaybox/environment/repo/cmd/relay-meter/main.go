// Command relay-meter counts what tenants are billed for (ADR 0012), closes finished days and
// exports them to finance, while it holds the meter lease (ADR 0010). Run two for failover.
//
//	RELAY_INSTANCE              this process (meter-1, meter-2)
//	RELAY_METER_FINANCE_URL     where closed days go (none: kept pending)
//	RELAY_METER_FINANCE_SECRET  the signing secret finance verifies with
//	RELAY_METER_GRACE           how long after its end a day closes (default 2h)
package main

import (
	"context"
	"log"
	"os"
	"os/signal"
	"syscall"
	"time"

	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/internal/metering"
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
		instance = "meter-1"
	}
	log.SetPrefix(instance + " ")
	pool, err := store.Open(ctx, "relay-meter "+instance, 4)
	if err != nil {
		log.Fatal(err)
	}
	defer pool.Close()
	if err := clock.Start(ctx, pool); err != nil {
		log.Fatal(err)
	}
	metrics.ServeFromEnv(ctx, "relay-meter")
	grace, _ := time.ParseDuration(os.Getenv("RELAY_METER_GRACE"))
	m := &metering.Meter{Pool: pool, Grace: grace, Logf: log.Printf}
	fin := metering.Finance{URL: os.Getenv("RELAY_METER_FINANCE_URL"), Secret: os.Getenv("RELAY_METER_FINANCE_SECRET")}
	sender := delivery.NewSender()
	lease := &singleton.Lease{Name: "meter", Instance: instance}
	go lease.Keep(ctx, pool)
	log.Printf("relay-meter %s: counting while holding the meter lease", instance)
	tick, stopTick := clock.Pace(5 * time.Second)
	defer stopTick()
	for {
		if lease.Held() {
			if err := cycle(ctx, m, sender, fin); err != nil && ctx.Err() == nil {
				log.Printf("meter: %v", err)
			}
		}
		select {
		case <-ctx.Done():
			return
		case <-tick:
		}
	}
}

// cycle counts until caught up, then closes, prepares and ships.
func cycle(ctx context.Context, m *metering.Meter, sender metering.Sender, fin metering.Finance) error {
	for {
		n, err := m.Step(ctx)
		if err != nil {
			return err
		}
		if n == 0 || ctx.Err() != nil {
			break
		}
	}
	days, err := m.Close(ctx)
	if err != nil {
		return err
	}
	for _, d := range days {
		log.Printf("meter: closed %s", d.Format("2006-01-02"))
	}
	if _, err := m.Prepare(ctx); err != nil {
		return err
	}
	_, err = m.Ship(ctx, sender, fin)
	return err
}
