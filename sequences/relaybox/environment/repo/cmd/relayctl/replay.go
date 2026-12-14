package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"strings"
	"time"

	"google.golang.org/protobuf/types/known/timestamppb"

	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/internal/replayjobs"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// relayctl replay: bulk replays and dead-letter redrives (ADR 0016). Create and cancel go through
// the Admin API (relay-api must run) as key-ops; relay-jobs runs the jobs; reads come from the
// database.

func init() {
	register("replay", command{cmdReplay,
		"replay (create --tenant T (--endpoint E | --subscription S) --from T --to T [--states dead,succeeded] --reason R | " +
			"list [--tenant T] [--status S] | show JOB | items JOB [--after SEQ] | cancel JOB [--reason R])"})
}

func cmdReplay(ctx context.Context, args []string) error {
	if len(args) == 0 {
		return errUsage
	}
	switch args[0] {
	case "create":
		fs := flag.NewFlagSet("replay create", flag.ContinueOnError)
		tenant := fs.String("tenant", "", "the tenant")
		endpoint := fs.String("endpoint", "", "every subscription of this endpoint")
		sub := fs.String("subscription", "", "this subscription")
		from := fs.String("from", "", "window start (RFC 3339, or a duration back from now: 6h, 2d)")
		to := fs.String("to", "", "window end (RFC 3339; default now)")
		states := fs.String("states", "dead", "dead, succeeded, or both")
		reason := fs.String("reason", "", "the support case or incident")
		if err := fs.Parse(args[1:]); err != nil || fs.NArg() > 0 || *tenant == "" || *from == "" || *reason == "" {
			return errUsage
		}
		_, pool, err := repoAndDB(ctx)
		if err != nil {
			return err
		}
		now, err := clock.Read(ctx, pool)
		pool.Close()
		if err != nil {
			return err
		}
		start, err := parseWhen(*from, now)
		if err != nil {
			return err
		}
		end := now
		if *to != "" {
			if end, err = parseWhen(*to, now); err != nil {
				return err
			}
		}
		conn, cctx, err := apiConn(ctx)
		if err != nil {
			return err
		}
		defer conn.Close()
		j, err := relayv1.NewAdminClient(conn).CreateReplayJob(withRequestID(cctx), &relayv1.CreateReplayJobRequest{
			Job: &relayv1.ReplayJob{TenantId: *tenant, EndpointId: *endpoint, SubscriptionId: *sub,
				FromTime: timestamppb.New(start), ToTime: timestamppb.New(end), States: splitList(*states), Reason: *reason}})
		if err != nil {
			return err
		}
		fmt.Printf("replay job %s: %s %s..%s (%s); relay-jobs runs it\n", j.GetId(), strings.Join(j.GetStates(), ","),
			start.UTC().Format(time.RFC3339), end.UTC().Format(time.RFC3339), j.GetReason())
		return nil
	case "list":
		fs := flag.NewFlagSet("replay list", flag.ContinueOnError)
		tenant := fs.String("tenant", "", "only this tenant's jobs")
		status := fs.String("status", "", "only jobs in this status")
		if err := fs.Parse(args[1:]); err != nil || fs.NArg() > 0 {
			return errUsage
		}
		_, pool, err := repoAndDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		jobs, err := replayjobs.List(ctx, pool, replayjobs.Filter{TenantID: *tenant, Status: *status, Limit: 200})
		if err != nil {
			return err
		}
		for _, j := range jobs {
			target := j.EndpointID
			if j.SubscriptionID != "" {
				target = j.SubscriptionID
			}
			fmt.Printf("%-26s %-16s %-24s %-9s %6d/%-6d %s\n", j.ID, j.TenantID, target, j.Status, j.Replayed+j.Skipped,
				j.Matched, j.Reason)
		}
		return nil
	case "show":
		if len(args) != 2 {
			return errUsage
		}
		_, pool, err := repoAndDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		j, err := replayjobs.Get(ctx, pool, args[1])
		if errors.Is(err, store.ErrNotFound) {
			return fmt.Errorf("no replay job %s", args[1])
		}
		if err != nil {
			return err
		}
		fmt.Printf("job        %s (%s)\ntenant     %s\n", j.ID, j.Status, j.TenantID)
		if j.EndpointID != "" {
			fmt.Printf("endpoint   %s\n", j.EndpointID)
		}
		if j.SubscriptionID != "" {
			fmt.Printf("subscription %s\n", j.SubscriptionID)
		}
		fmt.Printf("window     %s .. %s, %s deliveries\n", j.From.UTC().Format(time.RFC3339), j.To.UTC().Format(time.RFC3339),
			strings.Join(j.States, " and "))
		fmt.Printf("reason     %s (by %s)\n", j.Reason, j.CreatedBy)
		fmt.Printf("progress   %d replayed, %d passed over, of %d\n", j.Replayed, j.Skipped, j.Matched)
		if j.Error != "" {
			fmt.Printf("ended      %s\n", j.Error)
		}
		return nil
	case "items":
		if len(args) < 2 {
			return errUsage
		}
		fs := flag.NewFlagSet("replay items", flag.ContinueOnError)
		after := fs.Int64("after", 0, "after this delivery seq")
		if err := fs.Parse(args[2:]); err != nil || fs.NArg() > 0 {
			return errUsage
		}
		_, pool, err := repoAndDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		items, err := replayjobs.Items(ctx, pool, args[1], *after, 500)
		if err != nil {
			return err
		}
		for _, it := range items {
			status := ""
			if it.Status != 0 {
				status = fmt.Sprintf("%d", it.Status)
			}
			fmt.Printf("%10d %-34s %-16s %4s %s\n", it.Seq, it.DeliveryID, it.Outcome, status, it.Note)
		}
		return nil
	case "cancel":
		if len(args) < 2 {
			return errUsage
		}
		fs := flag.NewFlagSet("replay cancel", flag.ContinueOnError)
		reason := fs.String("reason", "", "why")
		if err := fs.Parse(args[2:]); err != nil || fs.NArg() > 0 {
			return errUsage
		}
		conn, cctx, err := apiConn(ctx)
		if err != nil {
			return err
		}
		defer conn.Close()
		j, err := relayv1.NewAdminClient(conn).CancelReplayJob(cctx, &relayv1.CancelReplayJobRequest{Id: args[1],
			Reason: *reason})
		if err != nil {
			return err
		}
		fmt.Printf("replay job %s cancelled after %d deliveries\n", j.GetId(), j.GetReplayed())
		return nil
	}
	return errUsage
}

// parseWhen reads an RFC 3339 time, or a duration back from now ("6h", "2d").
func parseWhen(s string, now time.Time) (time.Time, error) {
	if t, err := time.Parse(time.RFC3339, s); err == nil {
		return t, nil
	}
	d, err := parseDuration(s)
	if err != nil {
		return time.Time{}, fmt.Errorf("%q: an RFC 3339 time or a duration back from now", s)
	}
	return now.Add(-d), nil
}
