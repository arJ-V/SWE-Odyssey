package ops

import "context"

func init() {
	Register("backfill-attempt-counts", backfillAttemptCounts)
}

// backfillAttemptCounts fills deliveries.attempt for the deliveries made before the column
// existed (2025-06): their number of attempts in delivery_attempts. Step 0000 of the ledger. It
// works in batches and can run again: a delivery that has its count is not touched.
func backfillAttemptCounts(ctx context.Context, env Env) error {
	total := int64(0)
	for {
		tag, err := env.Pool.Exec(ctx, `UPDATE deliveries d SET attempt = GREATEST(c.n, 1)
			FROM (SELECT x.id, (SELECT count(*) FROM delivery_attempts a WHERE a.delivery_id = x.id) AS n
			      FROM deliveries x WHERE x.attempt IS NULL LIMIT 1000) c
			WHERE d.id = c.id`)
		if err != nil {
			return err
		}
		if tag.RowsAffected() == 0 {
			break
		}
		total += tag.RowsAffected()
	}
	env.Logf("backfill-attempt-counts: %d deliveries", total)
	return nil
}
