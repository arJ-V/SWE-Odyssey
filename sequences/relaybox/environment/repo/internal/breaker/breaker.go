// Package breaker is the per-endpoint circuit breaker (ADR 0004).
//
// Each endpoint has one row in endpoint_breakers, and only this package writes it (Go code here,
// or an ops step that calls it; `relayctl verify`, H4-breaker-write). The machine is declared in
// machine.yaml and generated into table_gen.go. Workers report every attempt's outcome (Report);
// the dispatcher's ticker (probe.go) moves open breakers to half-open, sends the probe and
// releases the held deliveries of breakers that closed. Every transition is a conditional update
// on the row's current state, so the ticker may run in every dispatcher process.
package breaker

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"

	"relaybox.invalid/relay/pkg/clock"
)

// Execer is a pool, a connection or a transaction.
type Execer interface {
	Exec(ctx context.Context, sql string, args ...any) (pgconn.CommandTag, error)
	Query(ctx context.Context, sql string, args ...any) (pgx.Rows, error)
	QueryRow(ctx context.Context, sql string, args ...any) pgx.Row
}

// Breaker is one endpoint's breaker row.
type Breaker struct {
	EndpointID       string
	State            string
	Failures         int
	ConsecutiveOpens int
	OpenedAt         *time.Time
	ReopenAt         *time.Time
	ProbeDeliveryID  string
}

// Init gives a new endpoint its breaker, closed.
func Init(ctx context.Context, q Execer, endpointID string) error {
	_, err := q.Exec(ctx, `INSERT INTO endpoint_breakers (endpoint_id, state, updated_at) VALUES ($1, $2, $3)
		ON CONFLICT (endpoint_id) DO NOTHING`, endpointID, Initial, clock.Now())
	return err
}

// Get reads an endpoint's breaker.
func Get(ctx context.Context, q Execer, endpointID string) (Breaker, error) {
	b := Breaker{EndpointID: endpointID}
	var probe *string
	err := q.QueryRow(ctx, `SELECT state, failures, consecutive_opens, opened_at, reopen_at, probe_delivery_id
		FROM endpoint_breakers WHERE endpoint_id = $1`, endpointID).
		Scan(&b.State, &b.Failures, &b.ConsecutiveOpens, &b.OpenedAt, &b.ReopenAt, &probe)
	if probe != nil {
		b.ProbeDeliveryID = *probe
	}
	return b, err
}

// Cooldown is how long a breaker stays open after its n-th consecutive open.
func Cooldown(n int) time.Duration {
	d := CooldownBase
	for i := 1; i < n; i++ {
		d *= CooldownFactor
		if d >= CooldownCap {
			return CooldownCap
		}
	}
	if d > CooldownCap {
		return CooldownCap
	}
	return d
}

// Report records the outcome of one attempt on an endpoint and returns the breaker's state
// after it. counts says whether the outcome counts against the endpoint (its class is in
// TripOnFor's set); probe, whether the attempt was the half-open probe.
// It locks the breaker row until the caller's transaction ends.
func Report(ctx context.Context, q Execer, endpointID string, counts, probe bool) (string, error) {
	now := clock.Now()
	var state string
	var failures, opens int
	var window *time.Time
	err := q.QueryRow(ctx, `SELECT state, failures, window_started_at, consecutive_opens
		FROM endpoint_breakers WHERE endpoint_id = $1 FOR UPDATE`, endpointID).Scan(&state, &failures, &window, &opens)
	if errors.Is(err, pgx.ErrNoRows) {
		return StateClosed, nil
	}
	if err != nil {
		return "", err
	}
	switch {
	case probe && state == StateHalfOpen && counts:
		return StateOpen, open(ctx, q, endpointID, opens+1, now, StateHalfOpen)
	case probe && state == StateHalfOpen:
		_, err := q.Exec(ctx, `UPDATE endpoint_breakers SET state = 'closed', failures = 0, window_started_at = NULL,
				consecutive_opens = 0, opened_at = NULL, reopen_at = NULL, probe_delivery_id = NULL,
				probe_started_at = NULL, updated_at = $2
			WHERE endpoint_id = $1 AND state = 'half_open'`, endpointID, now)
		return StateClosed, err
	case state != StateClosed || !counts:
		return state, nil
	}
	if window == nil || now.Sub(*window) > FailureWindow {
		failures, window = 0, &now
	}
	failures++
	if failures >= FailureThreshold {
		return StateOpen, open(ctx, q, endpointID, opens+1, now, StateClosed)
	}
	_, err = q.Exec(ctx, `UPDATE endpoint_breakers SET failures = $2, window_started_at = $3, updated_at = $4
		WHERE endpoint_id = $1 AND state = 'closed'`, endpointID, failures, *window, now)
	return StateClosed, err
}

// open moves the breaker from `from` to open, for its n-th consecutive open.
func open(ctx context.Context, q Execer, endpointID string, n int, now time.Time, from string) error {
	_, err := q.Exec(ctx, `UPDATE endpoint_breakers SET state = 'open', failures = 0, window_started_at = NULL,
			consecutive_opens = $2, opened_at = $3, reopen_at = $4, probe_started_at = NULL, updated_at = $3
		WHERE endpoint_id = $1 AND state = $5`, endpointID, n, now, now.Add(Cooldown(n)), from)
	return err
}
