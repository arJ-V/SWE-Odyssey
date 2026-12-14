// Command billing-sim is the billing service's event emitter (internal/billingsim); its admin
// API listens on RELAY_BILLING_ADDR (127.0.0.1:8099). It calls the bridge at RELAY_BRIDGE_ADDR
// with key-billing (RELAY_BILLING_KEY).
package main

import (
	"context"
	"log"
	"net/http"
	"os"
	"os/signal"
	"syscall"

	"relaybox.invalid/relay/internal/billingsim"
)

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	bridge := os.Getenv("RELAY_BRIDGE_ADDR")
	if bridge == "" {
		bridge = "127.0.0.1:8088"
	}
	key := os.Getenv("RELAY_BILLING_KEY")
	if key == "" {
		log.Fatal("RELAY_BILLING_KEY is not set (deploy/env/relay.env)")
	}
	addr := os.Getenv("RELAY_BILLING_ADDR")
	if addr == "" {
		addr = "127.0.0.1:8099"
	}
	sim := &billingsim.Sim{BridgeURL: "http://" + bridge, Key: key}
	server := &http.Server{Addr: addr, Handler: sim.Handler()}
	go func() {
		<-ctx.Done()
		_ = server.Close()
	}()
	log.Printf("billing-sim listening on %s, emitting through %s", addr, bridge)
	if err := server.ListenAndServe(); err != nil && err != http.ErrServerClosed {
		log.Fatal(err)
	}
}
