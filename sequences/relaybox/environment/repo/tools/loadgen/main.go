// Command loadgen ingests synthetic events for soak tests on a staging system: a number of tenants,
// each at its own rate, with a mix of event types and body sizes, for a duration. It reports what it
// sent and the API's latency. Never point it at production.
//
//	go run ./tools/loadgen -tenants t-load-1,t-load-2 -rate 50 -skew 4 -for 10m
//
// -skew makes the first tenant send skew times the others' rate, the shape of one large customer next
// to many small ones.
package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"log"
	"math/rand/v2"
	"os"
	"os/signal"
	"sort"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/google/uuid"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/metadata"

	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/pkg/clock"
)

var types = []string{"order.created", "order.paid", "order.shipped", "invoice.issued", "invoice.paid", "customer.updated"}

type stats struct {
	mu        sync.Mutex
	sent      map[string]int
	failed    map[string]int
	latencies []time.Duration
}

func (s *stats) record(tenant string, d time.Duration, err error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if err != nil {
		s.failed[tenant]++
		return
	}
	s.sent[tenant]++
	s.latencies = append(s.latencies, d)
}

func (s *stats) report() {
	s.mu.Lock()
	defer s.mu.Unlock()
	var tenants []string
	for t := range s.sent {
		tenants = append(tenants, t)
	}
	sort.Strings(tenants)
	for _, t := range tenants {
		fmt.Printf("%-20s %8d sent %6d failed\n", t, s.sent[t], s.failed[t])
	}
	if len(s.latencies) == 0 {
		return
	}
	sort.Slice(s.latencies, func(i, j int) bool { return s.latencies[i] < s.latencies[j] })
	q := func(p float64) time.Duration { return s.latencies[int(p*float64(len(s.latencies)-1))] }
	fmt.Printf("latency p50 %v p95 %v p99 %v max %v\n", q(0.5), q(0.95), q(0.99), s.latencies[len(s.latencies)-1])
}

func body(rng *rand.Rand, size int) string {
	items := make([]map[string]any, 1+size/120)
	for i := range items {
		items[i] = map[string]any{"sku": fmt.Sprintf("sku-%05d", rng.IntN(100000)), "qty": 1 + rng.IntN(5),
			"price_minor": 100 + rng.IntN(20000)}
	}
	raw, _ := json.Marshal(map[string]any{"id": uuid.NewString(), "items": items, "currency": "EUR"})
	return string(raw)
}

func main() {
	addr := flag.String("addr", "127.0.0.1:7400", "relay-api")
	tenantList := flag.String("tenants", "", "comma-separated tenant ids")
	rate := flag.Float64("rate", 20, "events per second per tenant")
	skew := flag.Float64("skew", 1, "the first tenant's rate is skew times the others'")
	size := flag.Int("size", 600, "typical body size in bytes")
	dur := flag.Duration("for", time.Minute, "how long")
	flag.Parse()
	key := os.Getenv("RELAY_LOADGEN_KEY")
	tenants := strings.Split(*tenantList, ",")
	if key == "" || *tenantList == "" || *rate <= 0 {
		log.Fatal("loadgen: RELAY_LOADGEN_KEY (a platform key with events:write) and -tenants are required")
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	ctx, cancel := context.WithTimeout(ctx, *dur)
	defer cancel()
	conn, err := grpc.NewClient(*addr, grpc.WithTransportCredentials(insecure.NewCredentials()))
	if err != nil {
		log.Fatal(err)
	}
	defer conn.Close()
	client := relayv1.NewEventsClient(conn)
	st := &stats{sent: map[string]int{}, failed: map[string]int{}}
	var wg sync.WaitGroup
	for i, tenant := range tenants {
		r := *rate
		if i == 0 {
			r *= *skew
		}
		wg.Add(1)
		go func(tenant string, r float64, seed uint64) {
			defer wg.Done()
			rng := rand.New(rand.NewPCG(seed, seed^0x9e3779b97f4a7c15))
			tick, stopTick := clock.Pace(time.Duration(float64(time.Second) / r))
			defer stopTick()
			for {
				select {
				case <-ctx.Done():
					return
				case <-tick:
				}
				md := metadata.Pairs("x-relay-key", key, "x-relay-request-id", uuid.NewString())
				started := clock.Real()
				_, err := client.Ingest(metadata.NewOutgoingContext(ctx, md), &relayv1.IngestRequest{Event: &relayv1.Event{
					TenantId: tenant, Type: types[rng.IntN(len(types))], PayloadJson: body(rng, *size), Source: "loadgen"}},
					grpc.WaitForReady(true))
				if ctx.Err() != nil {
					return
				}
				st.record(tenant, clock.Since(started), err)
			}
		}(strings.TrimSpace(tenant), r, uint64(i+1))
	}
	wg.Wait()
	st.report()
}
