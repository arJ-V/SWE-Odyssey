// Package housekeeping removes what the system no longer needs: rows whose purpose has expired. It
// runs in relay-jobs, under the same lease as replay jobs (ADR 0010), a small batch at a time so
// it never holds locks long. What each table keeps and for how long is decided by the ADR that owns
// the table; housekeeping only enforces it.
package housekeeping

import (
	"context"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/metrics"
)

// Batch is the most rows one statement removes.
const Batch = 5000

var prunedIdempotency = metrics.Default.Counter("relay_housekeeping_idempotency_pruned_total",
	"Expired idempotency rows removed.")

// PruneIdempotency removes stored responses whose 24 hours (ADR 0005, platform time) are over, at
// most Batch per call. It returns how many it removed; fewer than Batch means it caught up.
func PruneIdempotency(ctx context.Context, pool *pgxpool.Pool) (int64, error) {
	tag, err := pool.Exec(ctx, `DELETE FROM idempotency_keys WHERE ctid IN (
			SELECT ctid FROM idempotency_keys WHERE expires_at <= $1 ORDER BY expires_at LIMIT $2)`,
		clock.Now(), Batch)
	if err != nil {
		return 0, err
	}
	prunedIdempotency.Add(uint64(tag.RowsAffected()))
	return tag.RowsAffected(), nil
}

// Run prunes every interval while held reports true, until ctx ends; after a full batch it goes on
// at once, so a large backlog of expired rows drains without waiting.
func Run(ctx context.Context, p *pgxpool.Pool, held func() bool, every time.Duration, logf func(string, ...any)) {
	for ctx.Err() == nil {
		full := false
		if held() {
			n, err := PruneIdempotency(ctx, p)
			if err != nil && ctx.Err() == nil && logf != nil {
				logf("housekeeping: idempotency: %v", err)
			}
			full = n == Batch
		}
		if !full && !clock.Sleep(ctx, every) {
			return
		}
	}
}
