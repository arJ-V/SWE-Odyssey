// Command relay-bridge serves the v0 HTTP ingest API (internal/bridge) on RELAY_BRIDGE_ADDR
// (127.0.0.1:8088).
package main

import (
	"context"
	"log"
	"net/http"
	"os"
	"os/signal"
	"syscall"

	"relaybox.invalid/relay/internal/bridge"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/metrics"
	"relaybox.invalid/relay/pkg/natsx"
)

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	pool, err := store.Open(ctx, "relay-bridge", 8)
	if err != nil {
		log.Fatal(err)
	}
	defer pool.Close()
	if err := clock.Start(ctx, pool); err != nil {
		log.Fatal(err)
	}
	metrics.ServeFromEnv(ctx, "relay-bridge")
	nc, err := natsx.Connect("relay-bridge")
	if err != nil {
		log.Fatal(err)
	}
	defer nc.Close()
	js, err := natsx.JetStream(nc)
	if err != nil {
		log.Fatal(err)
	}
	addr := os.Getenv("RELAY_BRIDGE_ADDR")
	if addr == "" {
		addr = "127.0.0.1:8088"
	}
	server := &http.Server{Addr: addr, Handler: (&bridge.Bridge{Pool: pool, JS: js}).Handler()}
	go func() {
		<-ctx.Done()
		_ = server.Close()
	}()
	log.Printf("relay-bridge listening on %s", addr)
	if err := server.ListenAndServe(); err != nil && err != http.ErrServerClosed {
		log.Fatal(err)
	}
}
