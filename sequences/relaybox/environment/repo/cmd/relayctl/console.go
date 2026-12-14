package main

import (
	"context"
	"flag"
	"fmt"
	"os"
	"strings"
	"time"

	"github.com/google/uuid"
	"google.golang.org/grpc/metadata"
	"google.golang.org/protobuf/types/known/timestamppb"

	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/internal/breaker"
	"relaybox.invalid/relay/internal/console"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// The operator console (ADR 0011): `relayctl plans`, `relayctl quotas`, `relayctl dispatch expedite`
// and `relayctl breaker policy`. Writes go through the Console API (relay-api must run), as
// key-ops; reads come from the database.

func consoleClient(ctx context.Context) (relayv1.ConsoleClient, context.Context, func(), error) {
	repo, err := repoRoot("")
	if err != nil {
		return nil, nil, nil, err
	}
	loadEnv(repo)
	conn, cctx, err := apiConn(ctx)
	if err != nil {
		return nil, nil, nil, err
	}
	return relayv1.NewConsoleClient(conn), withRequestID(cctx), func() { conn.Close() }, nil
}

// withRequestID gives an idempotent call its request id (ADR 0005).
func withRequestID(ctx context.Context) context.Context {
	return metadata.AppendToOutgoingContext(ctx, "x-relay-request-id", uuid.NewString())
}

func fmtTime(t *time.Time) string {
	if t == nil {
		return "-"
	}
	return t.UTC().Format(time.RFC3339)
}

// relayctl plans (list | create NAME --weight N [--description TEXT])
func cmdPlans(ctx context.Context, args []string) error {
	if len(args) == 0 {
		return errUsage
	}
	switch args[0] {
	case "list":
		_, pool, err := repoAndDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		plans, err := console.ListPlans(ctx, pool)
		if err != nil {
			return err
		}
		for _, p := range plans {
			fmt.Printf("%-14s weight %d  %s (since %s)\n", p.Name, p.Weight, p.Description, p.CreatedAt.UTC().Format("2006-01-02"))
		}
		return nil
	case "describe":
		if len(args) != 3 {
			return errUsage
		}
		_, pool, err := repoAndDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		var p console.Plan
		if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
			var err error
			p, err = console.DescribePlan(ctx, tx, args[1], args[2])
			return err
		}); err != nil {
			return err
		}
		fmt.Printf("%s: %s\n", p.Name, p.Description)
		return nil
	case "create":
		if len(args) < 2 {
			return errUsage
		}
		fs := flag.NewFlagSet("plans create", flag.ContinueOnError)
		weight := fs.Int("weight", 0, "dispatch weight of the plan's tenants")
		desc := fs.String("description", "", "what the plan is")
		if err := fs.Parse(args[2:]); err != nil || fs.NArg() > 0 {
			return errUsage
		}
		c, cctx, done, err := consoleClient(ctx)
		if err != nil {
			return err
		}
		defer done()
		p, err := c.CreatePlan(cctx, &relayv1.CreatePlanRequest{Plan: &relayv1.Plan{Name: args[1], Weight: int32(*weight),
			Description: *desc}})
		if err != nil {
			return err
		}
		fmt.Printf("plan %s created, weight %d\n", p.GetName(), p.GetWeight())
		return nil
	}
	return errUsage
}

// relayctl quotas (list | set TENANT --weight N [--max-in-flight M] [--note TEXT] | history TENANT)
func cmdQuotas(ctx context.Context, args []string) error {
	if len(args) == 0 {
		return errUsage
	}
	switch args[0] {
	case "list":
		_, pool, err := repoAndDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		quotas, err := console.ListQuotas(ctx, pool)
		if err != nil {
			return err
		}
		now, err := clock.Read(ctx, pool)
		if err != nil {
			return err
		}
		for _, q := range quotas {
			if !q.HasQuota {
				fmt.Printf("%-20s %-12s no quota row\n", q.TenantID, q.Plan)
				continue
			}
			lane := ""
			if q.Expedited(now) {
				lane = "  expedited until " + fmtTime(q.ExpeditedUntil)
			}
			if q.Note != "" {
				lane += "  (" + q.Note + ")"
			}
			fmt.Printf("%-20s %-12s weight %d, max in flight %d%s\n", q.TenantID, q.Plan, q.Weight, q.MaxInFlight, lane)
		}
		return nil
	case "set":
		if len(args) < 2 {
			return errUsage
		}
		fs := flag.NewFlagSet("quotas set", flag.ContinueOnError)
		weight := fs.Int("weight", 0, "dispatch weight")
		max := fs.Int("max-in-flight", 500, "deliveries of the tenant in flight at once")
		note := fs.String("note", "", "why the weight is what it is (a contract, a support case)")
		if err := fs.Parse(args[2:]); err != nil || fs.NArg() > 0 {
			return errUsage
		}
		if *note == "" {
			c, cctx, done, err := consoleClient(ctx)
			if err != nil {
				return err
			}
			defer done()
			q, err := c.SetQuota(cctx, &relayv1.SetQuotaRequest{TenantId: args[1], Weight: int32(*weight),
				MaxInFlight: int32(*max)})
			if err != nil {
				return err
			}
			fmt.Printf("%s: weight %d, max in flight %d\n", q.GetTenantId(), q.GetWeight(), q.GetMaxInFlight())
			return nil
		}
		// With a note: the console's own write, in a store transaction (the API has no note field yet).
		_, pool, err := repoAndDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		var q console.Quota
		err = store.InTx(ctx, pool, func(tx *store.Tx) error {
			var err error
			q, err = console.SetQuotaNoted(ctx, tx, args[1], *weight, *max, *note)
			return err
		})
		if err != nil {
			return err
		}
		fmt.Printf("%s: weight %d, max in flight %d (%s)\n", q.TenantID, q.Weight, q.MaxInFlight, q.Note)
		return nil
	case "export":
		_, pool, err := repoAndDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		quotas, err := console.ListQuotas(ctx, pool)
		if err != nil {
			return err
		}
		plans, err := console.PlanWeights(ctx, pool)
		if err != nil {
			return err
		}
		return console.WriteQuotaCSV(os.Stdout, quotas, plans)
	case "import":
		if len(args) < 2 {
			return errUsage
		}
		fs := flag.NewFlagSet("quotas import", flag.ContinueOnError)
		apply := fs.Bool("apply", false, "make the changes (without it: show them)")
		if err := fs.Parse(args[2:]); err != nil || fs.NArg() > 0 {
			return errUsage
		}
		f, err := os.Open(args[1])
		if err != nil {
			return err
		}
		defer f.Close()
		rows, err := console.ReadQuotaCSV(f)
		if err != nil {
			return fmt.Errorf("%s: %w", args[1], err)
		}
		_, pool, err := repoAndDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		quotas, err := console.ListQuotas(ctx, pool)
		if err != nil {
			return err
		}
		plans, err := console.PlanWeights(ctx, pool)
		if err != nil {
			return err
		}
		changes, err := console.DiffQuotas(rows, quotas, plans)
		if err != nil {
			return err
		}
		for _, c := range changes {
			fmt.Println(c)
		}
		if len(changes) == 0 {
			fmt.Println("nothing to change")
			return nil
		}
		if !*apply {
			fmt.Printf("%d change(s); run again with --apply to make them\n", len(changes))
			return nil
		}
		if err := store.InTx(ctx, pool, func(tx *store.Tx) error { return console.ApplyQuotaChanges(ctx, tx, changes) }); err != nil {
			return err
		}
		fmt.Printf("%d change(s) made\n", len(changes))
		return nil
	case "history":
		if len(args) != 2 {
			return errUsage
		}
		_, pool, err := repoAndDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		rows, err := pool.Query(ctx, `SELECT recorded_at, kind, payload->'data' FROM audit_log
			WHERE aggregate = 'tenant' AND aggregate_id = $1 ORDER BY seq`, args[1])
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var at time.Time
			var kind string
			var data []byte
			if err := rows.Scan(&at, &kind, &data); err != nil {
				return err
			}
			fmt.Printf("%s  %-16s %s\n", at.UTC().Format(time.RFC3339), kind, data)
		}
		return rows.Err()
	}
	return errUsage
}

// relayctl dispatch expedite TENANT (--for DURATION | --until RFC3339 | --clear)
func cmdExpedite(ctx context.Context, args []string) error {
	if len(args) < 1 {
		return errUsage
	}
	fs := flag.NewFlagSet("dispatch expedite", flag.ContinueOnError)
	forDur := fs.String("for", "", "how long, from now (platform time): 2h, 1d")
	until := fs.String("until", "", "until when (RFC 3339, platform time)")
	clear := fs.Bool("clear", false, "close the tenant's expedite lane")
	if err := fs.Parse(args[1:]); err != nil || fs.NArg() > 0 {
		return errUsage
	}
	c, cctx, done, err := consoleClient(ctx)
	if err != nil {
		return err
	}
	defer done()
	var q *relayv1.TenantQuota
	switch {
	case *clear:
		q, err = c.ClearExpedite(cctx, &relayv1.ClearExpediteRequest{TenantId: args[0]})
	case *until != "" || *forDur != "":
		var end time.Time
		if *until != "" {
			end, err = time.Parse(time.RFC3339, *until)
		} else {
			var d time.Duration
			if d, err = parseDuration(*forDur); err == nil {
				_, pool, perr := repoAndDB(ctx)
				if perr != nil {
					return perr
				}
				now, cerr := clock.Read(ctx, pool)
				pool.Close()
				if cerr != nil {
					return cerr
				}
				end = now.Add(d)
			}
		}
		if err != nil {
			return err
		}
		q, err = c.ExpediteTenant(cctx, &relayv1.ExpediteTenantRequest{TenantId: args[0], ExpireTime: timestamppb.New(end)})
	default:
		return errUsage
	}
	if err != nil {
		return err
	}
	if q.GetExpeditedUntil() == nil {
		fmt.Printf("%s: not expedited\n", q.GetTenantId())
	} else {
		fmt.Printf("%s: expedited until %s\n", q.GetTenantId(), q.GetExpeditedUntil().AsTime().UTC().Format(time.RFC3339))
	}
	return nil
}

// relayctl breaker policy (show ENDPOINT | set ENDPOINT --trip-on a,b --until RFC3339 [--note T] | clear ENDPOINT)
func cmdBreakerPolicy(ctx context.Context, args []string) error {
	if len(args) < 2 {
		return errUsage
	}
	switch args[0] {
	case "show":
		_, pool, err := repoAndDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		p, ok, err := breaker.GetPolicy(ctx, pool, args[1])
		if err != nil {
			return err
		}
		fmt.Println(policyLine(p, ok))
		return nil
	case "set":
		fs := flag.NewFlagSet("breaker policy set", flag.ContinueOnError)
		tripOn := fs.String("trip-on", "", "outcome classes that count against the endpoint, comma-separated")
		until := fs.String("until", "", "until when the policy applies (RFC 3339, platform time)")
		note := fs.String("note", "", "why")
		if err := fs.Parse(args[2:]); err != nil || fs.NArg() > 0 || *tripOn == "" || *until == "" {
			return errUsage
		}
		end, err := time.Parse(time.RFC3339, *until)
		if err != nil {
			return err
		}
		c, cctx, done, err := consoleClient(ctx)
		if err != nil {
			return err
		}
		defer done()
		p, err := c.SetBreakerPolicy(cctx, &relayv1.SetBreakerPolicyRequest{Policy: &relayv1.BreakerPolicy{
			EndpointId: args[1], TripOn: strings.Split(*tripOn, ","), Until: timestamppb.New(end), Note: *note}})
		if err != nil {
			return err
		}
		fmt.Printf("%s: trip on %s until %s\n", p.GetEndpointId(), strings.Join(p.GetTripOn(), ","),
			p.GetUntil().AsTime().UTC().Format(time.RFC3339))
		return nil
	case "clear":
		c, cctx, done, err := consoleClient(ctx)
		if err != nil {
			return err
		}
		defer done()
		if _, err := c.ClearBreakerPolicy(cctx, &relayv1.ClearBreakerPolicyRequest{EndpointId: args[1]}); err != nil {
			return err
		}
		fmt.Printf("%s: no policy\n", args[1])
		return nil
	}
	return errUsage
}

func policyLine(p breaker.Policy, ok bool) string {
	if !ok {
		return "policy: none (the machine's trip_on)"
	}
	until := p.Until
	return fmt.Sprintf("policy: override [%s] until %s (set %s by %s: %s)", strings.Join(p.TripOn, ", "),
		fmtTime(&until), p.SetAt.UTC().Format("2006-01-02"), p.SetBy, p.Note)
}
