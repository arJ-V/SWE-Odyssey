// Command go-receiver is an example webhook receiver: it verifies each request's signature with
// sdk/go/relaysig, skips deliveries it has seen, answers 204 at once and hands the event to a
// worker goroutine.
package main

import (
	"io"
	"log"
	"net/http"
	"os"
	"sync"
	"time"

	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/sdk/go/relaysig"
)

type event struct {
	delivery, typ string
	body          []byte
}

// seen remembers delivery ids for a day (a real receiver keeps them in its database, in the same
// transaction as the work).
type seen struct {
	mu  sync.Mutex
	ids map[string]time.Time
}

func (s *seen) first(id string, now time.Time) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	for k, at := range s.ids {
		if now.Sub(at) > 24*time.Hour {
			delete(s.ids, k)
		}
	}
	if _, ok := s.ids[id]; ok {
		return false
	}
	s.ids[id] = now
	return true
}

func main() {
	secret := os.Getenv("RELAY_WEBHOOK_SECRET")
	if secret == "" {
		log.Fatal("RELAY_WEBHOOK_SECRET is required")
	}
	work := make(chan event, 1024)
	go func() {
		for e := range work {
			log.Printf("processing %s (%s, %d bytes)", e.delivery, e.typ, len(e.body))
		}
	}()
	dedupe := &seen{ids: map[string]time.Time{}}
	http.HandleFunc("POST /hooks", func(w http.ResponseWriter, r *http.Request) {
		body, err := io.ReadAll(io.LimitReader(r.Body, 1<<20))
		if err != nil {
			http.Error(w, "read", http.StatusBadRequest)
			return
		}
		// A receiver checks the signature's t against its own wall clock (pkg/clock.Real is the host's
		// clock; inside relaybox's repository every read of it goes through pkg/clock).
		now := clock.Real()
		if err := relaysig.Verify(r.Header, body, []string{secret}, now); err != nil {
			http.Error(w, err.Error(), http.StatusUnauthorized)
			return
		}
		id := r.Header.Get("X-Relay-Delivery")
		if !dedupe.first(id, now) {
			w.WriteHeader(http.StatusNoContent)
			return
		}
		select {
		case work <- event{delivery: id, typ: r.Header.Get("X-Relay-Event-Type"), body: body}:
			w.WriteHeader(http.StatusNoContent)
		default:
			// Our queue is full: let relaybox retry later rather than drop the event.
			http.Error(w, "busy", http.StatusServiceUnavailable)
		}
	})
	addr := os.Getenv("RECEIVER_ADDR")
	if addr == "" {
		addr = "127.0.0.1:8085"
	}
	log.Printf("receiving on http://%s/hooks", addr)
	log.Fatal(http.ListenAndServe(addr, nil))
}
