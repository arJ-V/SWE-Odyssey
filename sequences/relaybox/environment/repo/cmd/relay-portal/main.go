// Command relay-portal serves the customer portal's API (ADR 0019) on RELAY_PORTAL_ADDR
// (127.0.0.1:7600).
//
//	RELAY_PORTAL_ORIGINS   dashboard origins allowed to call it from a browser, comma-separated
package main

import (
	"context"
	"errors"
	"log"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/internal/portal"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/metrics"
)

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	pool, err := store.Open(ctx, "relay-portal", 10)
	if err != nil {
		log.Fatal(err)
	}
	defer pool.Close()
	if err := clock.Start(ctx, pool); err != nil {
		log.Fatal(err)
	}
	metrics.ServeFromEnv(ctx, "relay-portal")
	var origins []string
	for _, o := range strings.Split(os.Getenv("RELAY_PORTAL_ORIGINS"), ",") {
		if o = strings.TrimSpace(o); o != "" {
			origins = append(origins, o)
		}
	}
	addr := os.Getenv("RELAY_PORTAL_ADDR")
	if addr == "" {
		addr = "127.0.0.1:7600"
	}
	srv := &http.Server{Addr: addr, ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 30 * time.Second,
		WriteTimeout: 30 * time.Second, Handler: (&portal.Server{Pool: pool, Sender: delivery.NewSender(),
			AllowedOrigins: origins, Logf: log.Printf}).Handler()}
	go func() {
		<-ctx.Done()
		shut, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = srv.Shutdown(shut)
	}()
	log.Printf("relay-portal listening on %s", addr)
	if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
		log.Fatal(err)
	}
}
