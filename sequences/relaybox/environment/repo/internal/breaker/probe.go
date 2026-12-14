package breaker

import (
	"context"
	"fmt"

	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/pkg/clock"
)

// Dispatch is what the ticker needs from the dispatcher: the held deliveries of an endpoint
// (selected in internal/dispatch/claim.go) and a way to hand deliveries to the workers.
type Dispatch interface {
	OldestHeld(ctx context.Context, q Execer, endpointID string) (string, bool, error)
	HeldFor(ctx context.Context, q Execer, endpointID string) ([]string, error)
	ClosedWithHeld(ctx context.Context, q Execer) ([]string, error)
	PublishDirect(ctx context.Context, deliveryIDs []string, kind string) error
}

// Tick is the dispatcher's breaker ticker (loop breaker_ticker). It moves every open breaker
// whose cooldown has passed to half-open and sends its probe, and releases the held deliveries
// of breakers that closed.
func Tick(ctx context.Context, pool *pgxpool.Pool, d Dispatch) error {
	now := clock.Now()
	rows, err := pool.Query(ctx, `SELECT endpoint_id FROM endpoint_breakers
		WHERE (state = 'open' AND reopen_at <= $1) OR (state = 'half_open' AND probe_started_at IS NULL)
		ORDER BY endpoint_id`, now)
	if err != nil {
		return err
	}
	var due []string
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			rows.Close()
			return err
		}
		due = append(due, id)
	}
	rows.Close()
	for _, endpoint := range due {
		// A conditional transition: of the processes that find the same breaker due, one changes it.
		if _, err := pool.Exec(ctx, `UPDATE endpoint_breakers SET state = 'half_open', probe_started_at = $2, updated_at = $2
			WHERE endpoint_id = $1
			  AND ((state = 'open' AND reopen_at <= $2) OR (state = 'half_open' AND probe_started_at IS NULL))`,
			endpoint, now); err != nil {
			return err
		}
		if err := probe(ctx, pool, d, endpoint); err != nil {
			return fmt.Errorf("probe %s: %w", endpoint, err)
		}
	}
	closed, err := d.ClosedWithHeld(ctx, pool)
	if err != nil {
		return err
	}
	for _, endpoint := range closed {
		held, err := d.HeldFor(ctx, pool, endpoint)
		if err != nil {
			return err
		}
		if len(held) > 0 {
			if err := d.PublishDirect(ctx, held, "release"); err != nil {
				return fmt.Errorf("release %s: %w", endpoint, err)
			}
		}
	}
	return nil
}

// probe sends a half-open breaker's probe: the delivery it probed before, if that one is still
// waiting, or else the endpoint's oldest held delivery. With nothing held there is nothing to
// probe yet: the breaker stays half-open and the next due delivery is held, then probed.
func probe(ctx context.Context, pool *pgxpool.Pool, d Dispatch, endpoint string) error {
	var current *string
	if err := pool.QueryRow(ctx, `SELECT probe_delivery_id FROM endpoint_breakers WHERE endpoint_id = $1`,
		endpoint).Scan(&current); err != nil {
		return err
	}
	id := ""
	if current != nil {
		var state string
		err := pool.QueryRow(ctx, `SELECT state::text FROM deliveries WHERE id = $1`, *current).Scan(&state)
		if err == nil && (state == "held" || state == "in_flight") {
			id = *current
		}
	}
	if id == "" {
		oldest, ok, err := d.OldestHeld(ctx, pool, endpoint)
		if err != nil {
			return err
		}
		if !ok {
			_, err := pool.Exec(ctx, `UPDATE endpoint_breakers SET probe_started_at = NULL
				WHERE endpoint_id = $1 AND state = 'half_open'`, endpoint)
			return err
		}
		id = oldest
		if _, err := pool.Exec(ctx, `UPDATE endpoint_breakers SET probe_delivery_id = $2 WHERE endpoint_id = $1`,
			endpoint, id); err != nil {
			return err
		}
	}
	return d.PublishDirect(ctx, []string{id}, "probe")
}
