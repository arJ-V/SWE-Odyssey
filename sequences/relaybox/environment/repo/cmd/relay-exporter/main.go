// Command relay-exporter serves relaybox's database-side metrics (ADR 0018) for Prometheus on
// RELAY_EXPORTER_ADDR (127.0.0.1:9464), collected every RELAY_EXPORTER_EVERY (10s). One is enough:
// it only reads.
package main

import (
	"context"
	"errors"
	"log"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"relaybox.invalid/relay/internal/metrics"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	pool, err := store.Open(ctx, "relay-exporter", 2)
	if err != nil {
		log.Fatal(err)
	}
	defer pool.Close()
	if err := clock.Start(ctx, pool); err != nil {
		log.Fatal(err)
	}
	every, err := time.ParseDuration(os.Getenv("RELAY_EXPORTER_EVERY"))
	if err != nil || every < time.Second {
		every = 10 * time.Second
	}
	c := &metrics.Collector{Pool: pool}
	go func() {
		tick, stopTick := clock.Pace(every)
		defer stopTick()
		for {
			if _, err := c.Collect(ctx); err != nil && ctx.Err() == nil {
				log.Printf("collect: %v", err)
			}
			select {
			case <-ctx.Done():
				return
			case <-tick:
			}
		}
	}()
	addr := os.Getenv("RELAY_EXPORTER_ADDR")
	if addr == "" {
		addr = "127.0.0.1:9464"
	}
	mux := http.NewServeMux()
	mux.HandleFunc("GET /metrics", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/plain; version=0.0.4")
		metrics.WriteText(w, c.Last())
	})
	srv := &http.Server{Addr: addr, Handler: mux, ReadHeaderTimeout: 5 * time.Second}
	go func() {
		<-ctx.Done()
		shut, cancel := context.WithTimeout(context.Background(), 2*time.Second)
		defer cancel()
		_ = srv.Shutdown(shut)
	}()
	log.Printf("relay-exporter on %s, every %s", addr, every)
	if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
		log.Fatal(err)
	}
}
