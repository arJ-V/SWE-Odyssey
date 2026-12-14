package streamctl

// `streamctl finance-status`: the finance export's runs (ADR 0011), day by day. Every export of a
// day is a row of finance_export_runs and a file under the export directory; finance reads the
// latest run of each day. finance-status lists, per day, how many runs there were, the latest
// one's counts and totals, and whether its file is here and still has the checksum the run
// recorded. It reads; `streamctl finance export` and sy-finance-export write. The totals of a run
// are in its row and its file; finance-status is about whether the files are there.

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"os"
	"path/filepath"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"streamyard/internal/finance"
	"streamyard/pkg/eventtime"
	"streamyard/pkg/pg"
)

func init() {
	register("finance-status", "the finance export's runs by day, and their files (--day D | --from D --to D, --runs, --check)", runFinanceStatus)
}

// exportRun is a row of finance_export_runs.
type exportRun struct {
	id      int64
	day     time.Time
	at      time.Time
	path    string
	sha     string
	orders  int
	refunds int
}

// fileState is what the export directory holds for a run.
func fileState(dir string, r exportRun) (string, bool) {
	if r.path == "" {
		return "no file recorded (the run did not finish)", false
	}
	data, err := os.ReadFile(filepath.Join(dir, r.path))
	if os.IsNotExist(err) {
		return "not in " + dir, false
	}
	if err != nil {
		return err.Error(), false
	}
	sum := sha256.Sum256(data)
	if hex.EncodeToString(sum[:]) != r.sha {
		return "changed since the run (checksum differs): " + r.path, false
	}
	return "ok " + r.path, true
}

func runFinanceStatus(ctx context.Context, c *cli, args []string) error {
	fs := c.flags("finance-status")
	day := fs.String("day", "", "one day (2006-01-02)")
	from := fs.String("from", "", "the first day")
	to := fs.String("to", "", "the last day")
	runs := fs.Bool("runs", false, "every run of each day, not only the latest")
	check := fs.Bool("check", false, "exit 1 when a day's latest file is missing or changed")
	pos, err := parse(fs, args)
	if err != nil {
		return err
	}
	if len(pos) != 0 {
		return usage("usage: streamctl finance-status [--day D | --from D --to D] [--runs] [--check]")
	}
	if *day != "" && (*from != "" || *to != "") {
		return usage("give --day or --from/--to, not both")
	}
	if *day != "" {
		*from, *to = *day, *day
	}
	var lo, hi *eventtime.Day
	for _, x := range []struct {
		v   string
		dst **eventtime.Day
	}{{*from, &lo}, {*to, &hi}} {
		if x.v == "" {
			continue
		}
		d, err := eventtime.ParseDay(x.v)
		if err != nil {
			return usage("%v", err)
		}
		*x.dst = &d
	}
	if lo != nil && hi != nil && hi.Before(*lo) {
		return usage("--to is before --from")
	}
	pool, err := pg.Open(ctx, 1)
	if err != nil {
		return err
	}
	defer pool.Close()
	all, err := loadExportRuns(ctx, pool, lo, hi)
	if err != nil {
		return err
	}
	dir := finance.Dir(c.repo())
	byDay := map[string][]exportRun{}
	var days []string
	for _, r := range all {
		k := r.day.Format(time.DateOnly)
		if byDay[k] == nil {
			days = append(days, k)
		}
		byDay[k] = append(byDay[k], r)
	}
	if lo == nil && hi == nil && len(days) > 14 {
		c.printf("(the latest 14 of %d days with runs; give --from and --to for others)\n", len(days))
		days = days[len(days)-14:]
	}
	if len(days) == 0 {
		c.printf("no export runs")
		if lo != nil {
			c.printf(" from %s to %s", lo, hi)
		}
		c.printf("\n")
		return nil
	}
	c.printf("export directory %s\n", dir)
	c.printf("%-11s %-5s %-8s %-17s %-7s %-8s %s\n", "DAY", "RUNS", "LATEST", "RUN AT (UTC)", "ORDERS", "REFUNDS", "FILE")
	problems := 0
	for _, k := range days {
		rs := byDay[k]
		latest := rs[len(rs)-1]
		state, ok := fileState(dir, latest)
		if !ok {
			problems++
		}
		c.printf("%-11s %-5d %-8d %-17s %-7d %-8d %s\n", k, len(rs), latest.id, latest.at.UTC().Format("2006-01-02 15:04"),
			latest.orders, latest.refunds, state)
		if *runs && len(rs) > 1 {
			for _, r := range rs[:len(rs)-1] {
				st, _ := fileState(dir, r)
				c.printf("%-11s %-5s %-8d %-17s %-7d %-8d %s (superseded)\n", "", "", r.id, r.at.UTC().Format("2006-01-02 15:04"),
					r.orders, r.refunds, st)
			}
		}
	}
	if *check && problems > 0 {
		return fmt.Errorf("finance-status: %d day(s) whose latest export file is not as recorded", problems)
	}
	return nil
}

// loadExportRuns reads the runs of the days asked for, oldest day first and each day's runs in
// the order finance.Latest takes them (the latest last).
func loadExportRuns(ctx context.Context, pool *pgxpool.Pool, lo, hi *eventtime.Day) ([]exportRun, error) {
	var loT, hiT *time.Time
	if lo != nil {
		t := lo.Date()
		loT = &t
	}
	if hi != nil {
		t := hi.Date()
		hiT = &t
	}
	rows, err := pool.Query(ctx, `SELECT run_id, day, run_at, file_path, file_sha256, order_count, refund_count
FROM finance_export_runs
WHERE ($1::date IS NULL OR day >= $1) AND ($2::date IS NULL OR day <= $2)
ORDER BY day, run_at, run_id`, loT, hiT)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []exportRun
	for rows.Next() {
		var r exportRun
		if err := rows.Scan(&r.id, &r.day, &r.at, &r.path, &r.sha, &r.orders, &r.refunds); err != nil {
			return nil, err
		}
		out = append(out, r)
	}
	return out, rows.Err()
}
