package ops

import (
	"context"
	"fmt"
)

func init() {
	Register("backfill-daily-currency", "fill store_daily_totals.currency from each store's currency where it is missing", backfillDailyCurrency)
}

func backfillDailyCurrency(ctx context.Context, env *Env, _ []string) error {
	tag, err := env.Pool.Exec(ctx, `UPDATE store_daily_totals t SET currency = s.currency
FROM stores s WHERE s.id = t.store_id AND t.currency IS NULL`)
	if err != nil {
		return err
	}
	fmt.Fprintf(env.Out, "backfill-daily-currency: %d rows\n", tag.RowsAffected())
	return nil
}
