package dispatch

import (
	"context"

	"relaybox.invalid/relay/internal/retry"
	"relaybox.invalid/relay/pkg/clock"
)

// sweep gives up leases that expired (real time) and moves the retries that came due (platform
// time) on to their next attempt (retry.Redrive).
func (d *Dispatcher) sweep(ctx context.Context) error {
	if _, err := d.claim.ExpireLeases(ctx, d.pool, clock.Real()); err != nil {
		return err
	}
	due, err := d.claim.DueRetries(ctx, d.pool, clock.Now(), 500)
	if err != nil || len(due) == 0 {
		return err
	}
	return retry.Redrive(ctx, d.pool, d.pub, due)
}
