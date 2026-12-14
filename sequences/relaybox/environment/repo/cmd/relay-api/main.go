// Command relay-api serves the relay gRPC API (api/relay/v1) on RELAY_API_ADDR
// (127.0.0.1:7400).
package main

import (
	"context"
	"log"
	"net"
	"os"
	"os/signal"
	"syscall"

	"relaybox.invalid/relay/internal/api"
	"relaybox.invalid/relay/internal/auth"
	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/metrics"
)

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	pool, err := store.Open(ctx, "relay-api", 20)
	if err != nil {
		log.Fatal(err)
	}
	defer pool.Close()
	if err := clock.Start(ctx, pool); err != nil {
		log.Fatal(err)
	}
	metrics.ServeFromEnv(ctx, "relay-api")
	server, err := (&api.Server{Pool: pool, Sender: delivery.NewSender(), Usage: auth.NewUsageRecorder(ctx, pool)}).GRPC()
	if err != nil {
		log.Fatal(err)
	}
	addr := os.Getenv("RELAY_API_ADDR")
	if addr == "" {
		addr = "127.0.0.1:7400"
	}
	lis, err := net.Listen("tcp", addr)
	if err != nil {
		log.Fatal(err)
	}
	go func() {
		<-ctx.Done()
		server.GracefulStop()
	}()
	log.Printf("relay-api listening on %s", addr)
	if err := server.Serve(lis); err != nil {
		log.Fatal(err)
	}
}
