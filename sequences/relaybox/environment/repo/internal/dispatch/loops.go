package dispatch

import (
	"context"
	"time"
)

// Mode says where a loop runs (ADR 0010).
type Mode string

const (
	// EveryProcess loops run in every dispatcher process. Each step must be a conditional claim
	// that only one process can win (FOR UPDATE SKIP LOCKED, or an UPDATE whose WHERE checks the
	// row's current state); anything else is done once per process.
	EveryProcess Mode = "every_process"
	// Singleton loops run only in the process that holds their row of singletons
	// (pkg/singleton). The rows come from db/seed/singletons.sql; a singleton without its row
	// never runs.
	Singleton Mode = "singleton"
)

// Loop is one of the dispatcher's loops.
type Loop struct {
	Name  string
	Mode  Mode
	Every time.Duration
	Run   func(d *Dispatcher, ctx context.Context) error
}

// Loops are the dispatcher's loops. `relayctl status` lists them for each process.
var Loops = []Loop{
	// outbox event.ingested rows -> deliveries (fanout.go)
	{Name: "fan_out", Mode: EveryProcess, Every: 100 * time.Millisecond, Run: (*Dispatcher).fanOut},
	// claim due deliveries in the configured mode and hand them to the workers (claim.go, publish.go)
	{Name: "send", Mode: EveryProcess, Every: 50 * time.Millisecond, Run: (*Dispatcher).send},
	// due retries and expired leases (sweep.go)
	{Name: "sweep", Mode: EveryProcess, Every: 250 * time.Millisecond, Run: (*Dispatcher).sweep},
	// outbox rows -> audit_log and relay.changes.<kind> (changes.go)
	{Name: "change_relay", Mode: EveryProcess, Every: 200 * time.Millisecond, Run: (*Dispatcher).relayChanges},
	// half-open, probe and release (internal/breaker/probe.go)
	{Name: "breaker_ticker", Mode: EveryProcess, Every: 250 * time.Millisecond, Run: (*Dispatcher).tickBreakers},
	// LEGACY -> deliveries, for events from the v0 bridge (legacy.go)
	{Name: "legacy_consumer", Mode: EveryProcess, Every: 100 * time.Millisecond, Run: (*Dispatcher).consumeLegacy},
}
