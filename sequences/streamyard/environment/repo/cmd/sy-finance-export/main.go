// sy-finance-export exports days for finance (internal/finance):
//
//	sy-finance-export --day 2026-06-02
//	sy-finance-export --from 2026-06-01 --to 2026-06-07
//
// --check, --show and --diff read runs and their files instead of exporting (inspect.go).
package main

import (
	"context"
	"flag"
	"fmt"
	"os"

	"streamyard/internal/finance"
	"streamyard/internal/procs"
	"streamyard/pkg/eventtime"
	"streamyard/pkg/money"
	"streamyard/pkg/topics"
)

func main() {
	day := flag.String("day", "", "the day to export (2006-01-02)")
	from := flag.String("from", "", "first day of a range")
	to := flag.String("to", "", "last day of a range (inclusive)")
	flag.Parse()
	procs.Main("sy-finance-export", func(ctx context.Context, app *procs.App) error {
		first, last := *day, *day
		if first == "" {
			first, last = *from, *to
		}
		if readOnly() { // --check, --show, --diff (inspect.go): nothing is written
			if err := app.OpenPool(ctx, 2); err != nil {
				return err
			}
			return inspect(ctx, app.Pool, os.Stdout, first, last)
		}
		if first == "" || last == "" {
			return fmt.Errorf("give --day, or --from and --to")
		}
		d, err := eventtime.ParseDay(first)
		if err != nil {
			return err
		}
		end, err := eventtime.ParseDay(last)
		if err != nil {
			return err
		}
		if err := app.OpenPool(ctx, 3); err != nil { // one connection holds the day's lock
			return err
		}
		if err := app.LoadDirectory(ctx); err != nil {
			return err
		}
		for ; !end.Before(d); d = d.Next() {
			run, err := finance.ExportLocked(ctx, app.Pool, app.Dir, d, finance.Dir(topics.Root()), finance.LockWait)
			if err != nil {
				return fmt.Errorf("exporting %s: %w", d, err)
			}
			fmt.Printf("%s run %d: %d orders, %d refunds, daily %v, %s\n", d, run.RunID, run.OrderCount, run.RefundCount,
				totals(run.DailyGross), run.Path)
		}
		return nil
	})
}

func totals(t money.Totals) string {
	out := ""
	for _, cur := range []string{"EUR", "GBP"} {
		if v, ok := t[cur]; ok {
			out += fmt.Sprintf(" %s", money.Amount{Minor: v, Currency: cur})
		}
	}
	return out
}
