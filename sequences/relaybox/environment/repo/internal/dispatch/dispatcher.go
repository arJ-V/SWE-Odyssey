// Package dispatch is relay-dispatcher: it turns ingested events into deliveries, decides which
// due deliveries go out next and hands them to the workers over JetStream (ADR 0002).
//
// The work is a set of loops (loops.go). Only claim.go selects dispatchable deliveries
// (H5-claim-path), and every dispatch appends to dispatch_log (H5-dispatch-log): the log is the
// record of what was handed to a worker, which billing and the fairness report rely on.
package dispatch

import (
	"context"
	"encoding/json"
	"fmt"
	"log"
	"os"
	"path/filepath"
	"strconv"
	"sync/atomic"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/nats-io/nats.go"
	"github.com/nats-io/nats.go/jetstream"

	"relaybox.invalid/relay/internal/breaker"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/natsx"
	"relaybox.invalid/relay/pkg/singleton"
)

// Config is a dispatcher process's settings (deploy/services.yaml and deploy/env/relay.env). The
// claim mode is not one of them: it is a live setting (dispatch_settings, ADR 0002) that the send
// loop reads before every claim.
type Config struct {
	Instance    string        // RELAY_INSTANCE: dispatcher-1, dispatcher-2, ...
	MaxInFlight int           // RELAY_MAX_IN_FLIGHT: deliveries this process may have in flight
	Quantum     int           // RELAY_FAIR_QUANTUM: deliveries per unit of weight per cycle (fair mode)
	Lease       time.Duration // RELAY_LEASE: how long a dispatched delivery is this process's (real time)
	RunDir      string        // RELAY_RUN_DIR: where the process writes its status for `relayctl status`
}

// ConfigFromEnv reads a dispatcher's settings.
func ConfigFromEnv() (Config, error) {
	cfg := Config{Instance: os.Getenv("RELAY_INSTANCE"), MaxInFlight: 64, Quantum: 10, Lease: 30 * time.Second,
		RunDir: os.Getenv("RELAY_RUN_DIR")}
	if cfg.Instance == "" {
		cfg.Instance = "dispatcher-1"
	}
	for name, target := range map[string]*int{"RELAY_MAX_IN_FLIGHT": &cfg.MaxInFlight, "RELAY_FAIR_QUANTUM": &cfg.Quantum} {
		if v := os.Getenv(name); v != "" {
			n, err := strconv.Atoi(v)
			if err != nil || n <= 0 {
				return cfg, fmt.Errorf("%s %q: a positive number", name, v)
			}
			*target = n
		}
	}
	if v := os.Getenv("RELAY_LEASE"); v != "" {
		d, err := time.ParseDuration(v)
		if err != nil || d <= 0 {
			return cfg, fmt.Errorf("RELAY_LEASE %q: a duration", v)
		}
		cfg.Lease = d
	}
	return cfg, nil
}

// Dispatcher is one relay-dispatcher process.
type Dispatcher struct {
	cfg    Config
	pool   *pgxpool.Pool
	nc     *nats.Conn
	js     jetstream.JetStream
	claim  *Claim
	pub    *Publisher
	legacy jetstream.Consumer
	leases map[string]*singleton.Lease
	mode   atomic.Value // the claim mode the send loop last used, for `relayctl status`
}

// New sets a dispatcher up.
func New(cfg Config, pool *pgxpool.Pool, nc *nats.Conn) (*Dispatcher, error) {
	js, err := natsx.JetStream(nc)
	if err != nil {
		return nil, err
	}
	d := &Dispatcher{cfg: cfg, pool: pool, nc: nc, js: js, leases: map[string]*singleton.Lease{}}
	d.claim = &Claim{mode: "fair", instance: cfg.Instance, maxInFlight: cfg.MaxInFlight,
		quantum: cfg.Quantum, fair: newFairQueue()}
	d.pub = &Publisher{pool: pool, js: js, instance: cfg.Instance, lease: cfg.Lease}
	return d, nil
}

// Run runs every loop until ctx ends.
func (d *Dispatcher) Run(ctx context.Context) error {
	log.Printf("%s: max in flight %d", d.cfg.Instance, d.cfg.MaxInFlight)
	for _, l := range Loops {
		l := l
		run := func(ctx context.Context) error { return l.Run(d, ctx) }
		if l.Mode == Singleton {
			d.leases[l.Name] = singleton.Run(ctx, d.pool, l.Name, d.cfg.Instance, l.Every, run)
			continue
		}
		go func() {
			tick, stop := clock.Pace(l.Every)
			defer stop()
			for {
				if err := run(ctx); err != nil && ctx.Err() == nil {
					log.Printf("%s: %s: %v", d.cfg.Instance, l.Name, err)
				}
				select {
				case <-ctx.Done():
					return
				case <-tick:
				}
			}
		}()
	}
	tick, stop := clock.Pace(2 * time.Second)
	defer stop()
	for {
		d.writeStatus()
		select {
		case <-ctx.Done():
			return nil
		case <-tick:
		}
	}
}

func (d *Dispatcher) shownMode() string {
	if m, ok := d.mode.Load().(string); ok {
		return m
	}
	return "-"
}

// writeStatus records which loops this process runs, for `relayctl status`.
func (d *Dispatcher) writeStatus() {
	if d.cfg.RunDir == "" {
		return
	}
	type loopStatus struct {
		Name    string `json:"name"`
		Mode    Mode   `json:"mode"`
		Running bool   `json:"running"`
	}
	status := struct {
		Instance  string       `json:"instance"`
		PID       int          `json:"pid"`
		ClaimMode string       `json:"claim_mode"`
		Loops     []loopStatus `json:"loops"`
		Written   string       `json:"written"`
	}{Instance: d.cfg.Instance, PID: os.Getpid(), ClaimMode: d.shownMode(), Written: clock.Real().UTC().Format(time.RFC3339)}
	for _, l := range Loops {
		running := true
		if lease, ok := d.leases[l.Name]; ok {
			running = lease.Held()
		}
		status.Loops = append(status.Loops, loopStatus{Name: l.Name, Mode: l.Mode, Running: running})
	}
	raw, _ := json.MarshalIndent(status, "", " ")
	path := filepath.Join(d.cfg.RunDir, d.cfg.Instance+".status.json")
	_ = os.MkdirAll(d.cfg.RunDir, 0o755)
	_ = os.WriteFile(path+".tmp", raw, 0o644)
	_ = os.Rename(path+".tmp", path)
}

// send is the send loop: unless dispatching is paused, it holds the due deliveries of endpoints
// whose breaker is not closed, then claims due deliveries in the claim mode of the moment
// (dispatch_settings) and hands them to the workers.
func (d *Dispatcher) send(ctx context.Context) error {
	paused, _, err := store.DispatchPaused(ctx, d.pool)
	if err != nil || paused {
		return err
	}
	mode, err := store.ClaimMode(ctx, d.pool)
	if err != nil {
		return err
	}
	if err := d.claim.SetMode(mode); err != nil {
		return err
	}
	d.mode.Store(mode)
	now := clock.Now()
	if _, err := d.claim.HoldBlocked(ctx, d.pool, now); err != nil {
		return err
	}
	_, err = d.pub.Dispatch(ctx, func(tx pgx.Tx) ([]Claimed, error) { return d.claim.Next(ctx, tx, now) })
	return err
}

func (d *Dispatcher) tickBreakers(ctx context.Context) error {
	return breaker.Tick(ctx, d.pool, d)
}

// OldestHeld, HeldFor, ClosedWithHeld and PublishDirect make the dispatcher the breaker
// ticker's breaker.Dispatch.
func (d *Dispatcher) OldestHeld(ctx context.Context, q breaker.Execer, endpoint string) (string, bool, error) {
	return d.claim.OldestHeld(ctx, q, endpoint)
}

func (d *Dispatcher) HeldFor(ctx context.Context, q breaker.Execer, endpoint string) ([]string, error) {
	return d.claim.HeldFor(ctx, q, endpoint)
}

func (d *Dispatcher) ClosedWithHeld(ctx context.Context, q breaker.Execer) ([]string, error) {
	return d.claim.ClosedWithHeld(ctx, q)
}

func (d *Dispatcher) PublishDirect(ctx context.Context, ids []string, kind string) error {
	return d.pub.PublishDirect(ctx, ids, kind)
}
