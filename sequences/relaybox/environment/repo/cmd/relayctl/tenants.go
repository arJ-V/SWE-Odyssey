package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"strings"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/internal/console"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// relayctl tenants: the console's view of tenants (ADR 0011). Reads come from the database;
// contacts are console writes in a store transaction.

func init() {
	register("tenants", command{cmdTenants,
		"tenants (list [--plan P] [--no-quota] | show TENANT | summary | contacts TENANT [set KIND EMAIL [--name N] | remove KIND] | history TENANT)"})
}

func cmdTenants(ctx context.Context, args []string) error {
	if len(args) == 0 {
		return errUsage
	}
	_, pool, err := repoAndDB(ctx)
	if err != nil {
		return err
	}
	defer pool.Close()
	switch args[0] {
	case "list":
		fs := flag.NewFlagSet("tenants list", flag.ContinueOnError)
		plan := fs.String("plan", "", "only tenants on this plan")
		noQuota := fs.Bool("no-quota", false, "only tenants without a quota row")
		if err := fs.Parse(args[1:]); err != nil || fs.NArg() > 0 {
			return errUsage
		}
		now, err := clock.Read(ctx, pool)
		if err != nil {
			return err
		}
		after, n := "", 0
		for {
			tenants, next, err := console.ListTenants(ctx, pool, console.TenantFilter{Plan: *plan, NoQuota: *noQuota,
				After: after, Limit: 500})
			if err != nil {
				return err
			}
			for _, t := range tenants {
				fmt.Println(tenantLine(t, now))
				n++
			}
			if next == "" {
				break
			}
			after = next
		}
		fmt.Printf("%d tenant(s)\n", n)
		return nil
	case "show":
		if len(args) != 2 {
			return errUsage
		}
		t, err := console.GetTenantDetail(ctx, pool, args[1])
		if errors.Is(err, console.ErrNotFound) {
			return fmt.Errorf("no tenant %s", args[1])
		}
		if err != nil {
			return err
		}
		now, err := clock.Read(ctx, pool)
		if err != nil {
			return err
		}
		return showTenant(ctx, pool, t, now)
	case "summary":
		if len(args) != 1 {
			return errUsage
		}
		sums, err := console.SummarizePlans(ctx, pool)
		if err != nil {
			return err
		}
		fmt.Printf("%-14s %6s %8s %10s %10s %16s\n", "plan", "weight", "tenants", "quota rows", "expedited", "other weight")
		for _, s := range sums {
			fmt.Printf("%-14s %6d %8d %10d %10d %16d\n", s.Plan, s.Weight, s.Tenants, s.WithQuota, s.Expedited, s.ContractWt)
		}
		return nil
	case "contacts":
		return tenantContacts(ctx, pool, args[1:])
	case "history":
		if len(args) != 2 {
			return errUsage
		}
		return printHistory(ctx, pool, "tenant", args[1])
	}
	return errUsage
}

func tenantLine(t console.TenantDetail, now time.Time) string {
	quota := "no quota row"
	if t.HasQuota {
		quota = fmt.Sprintf("weight %d", t.Weight)
		if t.ExpeditedUntil != nil && t.ExpeditedUntil.After(now) {
			quota += ", expedited"
		}
	}
	return fmt.Sprintf("%-22s %-12s %-22s %3d key(s) %3d endpoint(s) %3d subscription(s)", t.ID, t.Plan, quota,
		t.Keys, t.Endpoints, t.Subscriptions)
}

func showTenant(ctx context.Context, pool store.Querier, t console.TenantDetail, now time.Time) error {
	fmt.Printf("tenant    %s (%s)\n", t.ID, t.Name)
	fmt.Printf("plan      %s\n", t.Plan)
	fmt.Printf("created   %s\n", t.CreatedAt.UTC().Format(time.RFC3339))
	if t.HasQuota {
		fmt.Printf("quota     weight %d, max in flight %d\n", t.Weight, t.MaxInFlight)
		if t.QuotaNote != "" {
			fmt.Printf("          %s\n", t.QuotaNote)
		}
		if t.ExpeditedUntil != nil && t.ExpeditedUntil.After(now) {
			fmt.Printf("expedited until %s\n", fmtTime(t.ExpeditedUntil))
		}
	} else {
		fmt.Println("quota     none (fair dispatch does not serve the tenant)")
	}
	fmt.Printf("config    %d key(s), %d endpoint(s), %d subscription(s)\n", t.Keys, t.Endpoints, t.Subscriptions)
	contacts, err := console.ListContacts(ctx, pool, t.ID)
	if err != nil {
		return err
	}
	for _, c := range contacts {
		name := ""
		if c.Name != "" {
			name = " (" + c.Name + ")"
		}
		fmt.Printf("contact   %-10s %s%s\n", c.Kind, c.Email, name)
	}
	return nil
}

func tenantContacts(ctx context.Context, pool *pgxpool.Pool, args []string) error {
	if len(args) == 0 {
		return errUsage
	}
	tenant := args[0]
	if len(args) == 1 {
		contacts, err := console.ListContacts(ctx, pool, tenant)
		if err != nil {
			return err
		}
		if len(contacts) == 0 {
			fmt.Printf("%s has no contacts\n", tenant)
		}
		for _, c := range contacts {
			fmt.Printf("%-10s %-32s %s (updated %s)\n", c.Kind, c.Email, c.Name, c.UpdatedAt.UTC().Format(time.RFC3339))
		}
		return nil
	}
	switch args[1] {
	case "set":
		if len(args) < 4 {
			return errUsage
		}
		fs := flag.NewFlagSet("tenants contacts set", flag.ContinueOnError)
		name := fs.String("name", "", "the contact's name")
		if err := fs.Parse(args[4:]); err != nil || fs.NArg() > 0 {
			return errUsage
		}
		var c console.Contact
		err := store.InTx(ctx, pool, func(tx *store.Tx) error {
			var err error
			c, err = console.SetContact(ctx, tx, console.Contact{TenantID: tenant, Kind: args[2], Email: args[3],
				Name: *name})
			return err
		})
		if err != nil {
			return err
		}
		fmt.Printf("%s: %s contact %s\n", c.TenantID, c.Kind, c.Email)
		return nil
	case "remove":
		if len(args) != 3 {
			return errUsage
		}
		err := store.InTx(ctx, pool, func(tx *store.Tx) error { return console.RemoveContact(ctx, tx, tenant, args[2]) })
		if errors.Is(err, console.ErrNotFound) {
			return fmt.Errorf("%s has no %s contact", tenant, args[2])
		}
		if err != nil {
			return err
		}
		fmt.Printf("%s: %s contact removed\n", tenant, args[2])
		return nil
	}
	return errUsage
}

// printHistory prints an object's recorded changes (the console's audit trail view).
func printHistory(ctx context.Context, q store.Querier, aggregate, id string) error {
	changes, err := console.History(ctx, q, aggregate, id)
	if errors.Is(err, console.ErrNoHistory) {
		fmt.Printf("%s %s: no recorded change\n", aggregate, id)
		return nil
	}
	if err != nil {
		return err
	}
	for _, c := range changes {
		var parts []string
		for _, k := range c.ChangedKeys() {
			parts = append(parts, fmt.Sprintf("%s=%v", k, c.Data[k]))
		}
		fmt.Printf("%s  %-30s %s\n", c.RecordedAt.UTC().Format(time.RFC3339), c.Kind, strings.Join(parts, " "))
	}
	return nil
}
