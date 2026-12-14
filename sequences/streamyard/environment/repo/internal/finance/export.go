// Package finance writes finance's daily export (sy-finance-export, ADR 0011): for one day, the
// orders placed at every store (by store-local day), the refunds created that day (by UTC day,
// as payments books them), and the stores' daily totals. One CSV file per run under the export
// directory, and one row in finance_export_runs with the file's checksum and its totals per
// currency, which finance reconciles against.
//
// Re-running a day writes a new run; finance takes the latest run of a day.
package finance

import (
	"context"
	"crypto/sha256"
	"encoding/csv"
	"encoding/hex"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"streamyard/internal/refunds"
	"streamyard/pkg/eventtime"
	"streamyard/pkg/money"
	"streamyard/pkg/stores"
)

// Run is one export run.
type Run struct {
	RunID       int64
	Day         eventtime.Day
	Path        string
	SHA256      string
	OrderCount  int
	RefundCount int
	OrdersGross money.Totals
	Refunds     money.Totals
	DailyGross  money.Totals
}

// Dir returns the export directory: SY_EXPORT_DIR, or var/exports under the repository.
func Dir(root string) string {
	if d := os.Getenv("SY_EXPORT_DIR"); d != "" {
		return d
	}
	return filepath.Join(root, "var", "exports")
}

// Export exports one day.
func Export(ctx context.Context, pool *pgxpool.Pool, dir *stores.Directory, day eventtime.Day, outDir string) (*Run, error) {
	run := &Run{Day: day, OrdersGross: money.Totals{}, Refunds: money.Totals{}, DailyGross: money.Totals{}}
	var b strings.Builder
	w := csv.NewWriter(&b)
	_ = w.Write([]string{"# streamyard finance export", day.String()})

	_ = w.Write([]string{"section", "orders"})
	_ = w.Write([]string{"order_id", "store_id", "placed_at", "currency", "gross_minor", "coupon"})
	for _, st := range dir.Stores() {
		zone := st.Zone()
		rows, err := pool.Query(ctx, `SELECT order_id, placed_at, currency, gross_minor, coalesce(coupon_code, '')
FROM orders WHERE store_id = $1 AND placed_at >= $2 AND placed_at < $3 AND status = 'placed'
ORDER BY placed_at, order_id`, st.ID, day.Start(zone), day.End(zone))
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var id, cur, coupon string
			var at time.Time
			var gross int64
			if err := rows.Scan(&id, &at, &cur, &gross, &coupon); err != nil {
				rows.Close()
				return nil, err
			}
			_ = w.Write([]string{id, st.ID, at.UTC().Format(time.RFC3339), cur, strconv.FormatInt(gross, 10), coupon})
			run.OrderCount++
			run.OrdersGross.Add(gross, cur)
		}
		rows.Close()
		if err := rows.Err(); err != nil {
			return nil, err
		}
	}

	_ = w.Write([]string{"section", "refunds"})
	_ = w.Write([]string{"refund_id", "order_id", "created_at", "currency", "amount_minor", "reason_code"})
	list, err := refunds.Between(ctx, pool, day.Start(time.UTC), day.End(time.UTC))
	if err != nil {
		return nil, err
	}
	for _, r := range list {
		_ = w.Write([]string{r.RefundID, r.OrderID, r.CreatedAt.UTC().Format(time.RFC3339), r.Currency,
			strconv.FormatInt(r.AmountMinor, 10), r.ReasonCode})
		run.RefundCount++
		run.Refunds.Add(r.AmountMinor, r.Currency)
	}

	_ = w.Write([]string{"section", "daily"})
	_ = w.Write([]string{"store_id", "day", "currency", "orders", "gross_minor"})
	rows, err := pool.Query(ctx, `SELECT t.store_id, coalesce(t.currency, s.currency), t.orders, t.gross_minor
FROM store_daily_totals t JOIN stores s ON s.id = t.store_id WHERE t.day = $1 ORDER BY t.store_id`, day.Date())
	if err != nil {
		return nil, err
	}
	for rows.Next() {
		var store, cur string
		var n int
		var gross int64
		if err := rows.Scan(&store, &cur, &n, &gross); err != nil {
			rows.Close()
			return nil, err
		}
		_ = w.Write([]string{store, day.String(), cur, strconv.Itoa(n), strconv.FormatInt(gross, 10)})
		run.DailyGross.Add(gross, cur)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return nil, err
	}
	w.Flush()
	if err := w.Error(); err != nil {
		return nil, err
	}

	sum := sha256.Sum256([]byte(b.String()))
	run.SHA256 = hex.EncodeToString(sum[:])
	err = pool.QueryRow(ctx, `INSERT INTO finance_export_runs (day, file_path, file_sha256, order_count, refund_count, orders_gross, refunds_total, daily_gross)
VALUES ($1, '', $2, $3, $4, $5, $6, $7) RETURNING run_id`, day.Date(), run.SHA256, run.OrderCount, run.RefundCount,
		map[string]int64(run.OrdersGross), map[string]int64(run.Refunds), map[string]int64(run.DailyGross)).Scan(&run.RunID)
	if err != nil {
		return nil, fmt.Errorf("finance: recording the run: %w", err)
	}
	rel := filepath.Join(day.String(), fmt.Sprintf("run-%d.csv", run.RunID))
	if err := os.MkdirAll(filepath.Join(outDir, day.String()), 0o755); err != nil {
		return nil, err
	}
	if err := os.WriteFile(filepath.Join(outDir, rel), []byte(b.String()), 0o644); err != nil {
		return nil, err
	}
	run.Path = rel
	if _, err := pool.Exec(ctx, `UPDATE finance_export_runs SET file_path = $2 WHERE run_id = $1`, run.RunID, rel); err != nil {
		return nil, err
	}
	return run, nil
}

// Latest returns the latest run of a day.
func Latest(ctx context.Context, pool *pgxpool.Pool, day eventtime.Day) (*Run, error) {
	run := &Run{Day: day}
	var og, rt, dg map[string]int64
	err := pool.QueryRow(ctx, `SELECT run_id, file_path, file_sha256, order_count, refund_count, orders_gross, refunds_total, daily_gross
FROM finance_export_runs WHERE day = $1 ORDER BY run_at DESC, run_id DESC LIMIT 1`, day.Date()).Scan(
		&run.RunID, &run.Path, &run.SHA256, &run.OrderCount, &run.RefundCount, &og, &rt, &dg)
	if err == pgx.ErrNoRows {
		return nil, nil
	}
	run.OrdersGross, run.Refunds, run.DailyGross = og, rt, dg
	return run, err
}
