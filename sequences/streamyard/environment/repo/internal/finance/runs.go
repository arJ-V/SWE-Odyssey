package finance

// Reading runs back (finance_export_runs): one run by id, and the runs of a range of days. Export
// writes them; nothing here changes a run (ADR 0011: re-running a day writes a new run).

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"streamyard/pkg/eventtime"
)

// RunInfo is a run with the time it was made.
type RunInfo struct {
	Run
	RunAt time.Time
}

// ErrNoRun is returned for a run id that does not exist.
var ErrNoRun = errors.New("finance: no such run")

const runColumns = `run_id, day, run_at, file_path, file_sha256, order_count, refund_count, orders_gross, refunds_total, daily_gross`

func scanRun(row pgx.Row) (*RunInfo, error) {
	var ri RunInfo
	var day time.Time
	var og, rt, dg map[string]int64
	if err := row.Scan(&ri.RunID, &day, &ri.RunAt, &ri.Path, &ri.SHA256, &ri.OrderCount, &ri.RefundCount, &og, &rt, &dg); err != nil {
		return nil, err
	}
	ri.Day = eventtime.DayOf(day, time.UTC)
	ri.RunAt = ri.RunAt.UTC()
	ri.OrdersGross, ri.Refunds, ri.DailyGross = og, rt, dg
	return &ri, nil
}

// RunByID returns one run.
func RunByID(ctx context.Context, pool *pgxpool.Pool, id int64) (*RunInfo, error) {
	ri, err := scanRun(pool.QueryRow(ctx, `SELECT `+runColumns+` FROM finance_export_runs WHERE run_id = $1`, id))
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, ErrNoRun
	}
	return ri, err
}

// Runs returns the runs of the days from first to last (inclusive), by day and then oldest first.
// latestOnly keeps the latest run of each day (the one finance takes).
func Runs(ctx context.Context, pool *pgxpool.Pool, first, last eventtime.Day, latestOnly bool) ([]*RunInfo, error) {
	sql := `SELECT ` + runColumns + ` FROM finance_export_runs WHERE day >= $1 AND day <= $2 ORDER BY day, run_at, run_id`
	if latestOnly {
		sql = `SELECT DISTINCT ON (day) ` + runColumns + ` FROM finance_export_runs WHERE day >= $1 AND day <= $2
ORDER BY day, run_at DESC, run_id DESC`
	}
	rows, err := pool.Query(ctx, sql, first.Date(), last.Date())
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []*RunInfo
	for rows.Next() {
		ri, err := scanRun(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, ri)
	}
	return out, rows.Err()
}
