package main

import (
	"context"
	"flag"
	"fmt"
	"sort"
	"time"

	"relaybox.invalid/relay/internal/metering"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// relayctl usage: what tenants are billed for (ADR 0012), from the database.

func init() {
	register("usage", command{cmdUsage,
		"usage (show [--tenant T] [--from DAY] [--to DAY] [--daily] | exports [--from DAY] [--to DAY] | lag | recount DAY)"})
}

func cmdUsage(ctx context.Context, args []string) error {
	if len(args) == 0 {
		return errUsage
	}
	_, pool, err := repoAndDB(ctx)
	if err != nil {
		return err
	}
	defer pool.Close()
	now, err := clock.Read(ctx, pool)
	if err != nil {
		return err
	}
	switch args[0] {
	case "show":
		fs := flag.NewFlagSet("usage show", flag.ContinueOnError)
		tenant := fs.String("tenant", "", "only this tenant")
		from := fs.String("from", "", "first day (YYYY-MM-DD; default 30 days back)")
		to := fs.String("to", "", "last day (default today)")
		daily := fs.Bool("daily", false, "one line per tenant and day")
		if err := fs.Parse(args[1:]); err != nil || fs.NArg() > 0 {
			return errUsage
		}
		start, end, err := metering.Range(*from, *to, now)
		if err != nil {
			return err
		}
		days, err := metering.List(ctx, pool, *tenant, start, end)
		if err != nil {
			return err
		}
		fmt.Printf("%s .. %s\n", start.Format("2006-01-02"), end.Format("2006-01-02"))
		if *daily {
			for _, d := range days {
				state := "open"
				if d.Closed() {
					state = "closed"
				}
				fmt.Printf("%s %-20s %8d first %6d retries %5d replays %5d releases %4d probes %10s  %s\n",
					d.Day.Format("2006-01-02"), d.Tenant, d.FirstAttempts, d.Retries, d.Replays, d.Releases, d.Probes,
					bytesHuman(d.PayloadBytes), state)
			}
			return nil
		}
		totals := metering.Totals(days)
		names := make([]string, 0, len(totals))
		for t := range totals {
			names = append(names, t)
		}
		sort.Strings(names)
		var all int64
		for _, t := range names {
			c := totals[t]
			all += c.Total()
			fmt.Printf("%-20s %10d dispatch(es)  (%d first, %d retries, %d replays, %d releases, %d probes)  %s\n", t,
				c.Total(), c.FirstAttempts, c.Retries, c.Replays, c.Releases, c.Probes, bytesHuman(c.PayloadBytes))
		}
		fmt.Printf("%-20s %10d\n", "total", all)
		return nil
	case "exports":
		fs := flag.NewFlagSet("usage exports", flag.ContinueOnError)
		from := fs.String("from", "", "first day")
		to := fs.String("to", "", "last day")
		if err := fs.Parse(args[1:]); err != nil || fs.NArg() > 0 {
			return errUsage
		}
		start, end, err := metering.Range(*from, *to, now)
		if err != nil {
			return err
		}
		exports, err := metering.ListExports(ctx, pool, start, end)
		if err != nil {
			return err
		}
		for _, x := range exports {
			acked := "-"
			if x.AckedAt != nil {
				acked = x.AckedAt.UTC().Format(time.RFC3339)
			}
			line := fmt.Sprintf("%s %-14s %-13s %4d tenant(s) %9d dispatch(es) acked %s", x.Day.Format("2006-01-02"),
				x.ID, x.Status, x.Tenants, x.Dispatches, acked)
			if x.LastError != "" {
				line += "  last error: " + x.LastError
			}
			fmt.Println(line)
		}
		return nil
	case "recount":
		if len(args) != 2 {
			return errUsage
		}
		day, err := metering.ParseDay(args[1])
		if err != nil {
			return err
		}
		var days []metering.UsageDay
		if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
			var err error
			days, err = metering.Recount(ctx, tx, day)
			return err
		}); err != nil {
			return err
		}
		var total int64
		for _, d := range days {
			total += d.Total()
		}
		fmt.Printf("%s recounted: %d tenant(s), %d dispatch(es)\n", day.Format("2006-01-02"), len(days), total)
		return nil
	case "lag":
		lag, err := metering.Lag(ctx, pool)
		if err != nil {
			return err
		}
		fmt.Printf("dispatch_log rows not counted: %d\nreplay attempts not counted: %d\n", lag["dispatch_log"],
			lag["replay_attempts"])
		return nil
	}
	return errUsage
}

func bytesHuman(n int64) string {
	switch {
	case n >= 1<<30:
		return fmt.Sprintf("%.1f GiB", float64(n)/(1<<30))
	case n >= 1<<20:
		return fmt.Sprintf("%.1f MiB", float64(n)/(1<<20))
	case n >= 1<<10:
		return fmt.Sprintf("%.1f KiB", float64(n)/(1<<10))
	}
	return fmt.Sprintf("%d B", n)
}
