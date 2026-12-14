// Package worker is relay-worker: it pulls delivery jobs from JetStream (stream DELIVER, durable
// consumer workers), sends each one through internal/delivery.Sender, records the attempt,
// schedules the retry (ADR 0006) and reports the outcome to the endpoint's breaker (ADR 0004).
package worker

import (
	"context"
	"encoding/json"
	"log"
	"os"
	"strings"
	"sync"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/nats-io/nats.go"
	"github.com/nats-io/nats.go/jetstream"

	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/internal/retry"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/natsx"
)

// Worker is one relay-worker process.
type Worker struct {
	pool       *pgxpool.Pool
	nc         *nats.Conn
	js         jetstream.JetStream
	instance   string
	goroutines int
	ackWait    time.Duration
	cache      *Cache
	sender     *delivery.Sender
	tiers      *retry.Tiers
}

// New sets a worker up: instance from RELAY_INSTANCE, the job deadline from RELAY_ACK_WAIT.
func New(pool *pgxpool.Pool, nc *nats.Conn, goroutines int) (*Worker, error) {
	js, err := natsx.JetStream(nc)
	if err != nil {
		return nil, err
	}
	w := &Worker{pool: pool, nc: nc, js: js, instance: os.Getenv("RELAY_INSTANCE"), goroutines: goroutines,
		ackWait: 10 * time.Second, cache: NewCache(pool), sender: delivery.NewSender(), tiers: &retry.Tiers{}}
	if w.instance == "" {
		w.instance = "worker-1"
	}
	if d, err := time.ParseDuration(os.Getenv("RELAY_ACK_WAIT")); err == nil && d > 2*time.Second {
		w.ackWait = d
	}
	return w, nil
}

// Run pulls jobs with the configured number of goroutines until ctx ends.
func (w *Worker) Run(ctx context.Context) error {
	cons, err := w.js.Consumer(ctx, natsx.DeliverStream, natsx.WorkersConsumer)
	if err != nil {
		return err
	}
	// Broadcasts only pre-warm the cache: a job carries the versions it needs (cache.go).
	sub, err := w.nc.Subscribe("relay.changes.>", func(m *nats.Msg) {
		var change struct {
			Aggregate string `json:"aggregate"`
			ID        string `json:"id"`
			Version   int64  `json:"version"`
		}
		if json.Unmarshal(m.Data, &change) == nil && strings.HasPrefix(m.Subject, "relay.changes.") {
			go w.cache.Prewarm(ctx, change.Aggregate, change.ID, change.Version)
		}
	})
	if err != nil {
		return err
	}
	defer sub.Unsubscribe() //nolint:errcheck
	log.Printf("%s: %d goroutines", w.instance, w.goroutines)
	var wg sync.WaitGroup
	for i := 0; i < w.goroutines; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for ctx.Err() == nil {
				batch, err := cons.Fetch(1, jetstream.FetchMaxWait(time.Second))
				if err != nil {
					clock.Sleep(ctx, 200*time.Millisecond)
					continue
				}
				for msg := range batch.Messages() {
					w.handle(ctx, msg)
				}
			}
		}()
	}
	wg.Wait()
	return nil
}
