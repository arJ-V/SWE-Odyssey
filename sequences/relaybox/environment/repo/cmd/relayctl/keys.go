package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"strings"
	"time"

	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/internal/console"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// relayctl keys: API keys (ADR 0005, ADR 0011). Create, scope changes and revocation go through the
// Console API (relay-api must run) as key-ops; a roll is the console's own transaction (create and
// revoke together, which the API has no single call for); reads come from the database.

func init() {
	register("keys", command{cmdKeys,
		"keys (list [--tenant T] [--platform] [--all] [--scope S] | show KEY | create [--tenant T] --scopes S,... [--description D] | " +
			"scopes KEY S,... [--note N] | revoke KEY [--note N] | roll KEY [--note N] | stale [--days N] | scopes-list | history KEY)"})
}

func cmdKeys(ctx context.Context, args []string) error {
	if len(args) == 0 {
		return errUsage
	}
	switch args[0] {
	case "list":
		fs := flag.NewFlagSet("keys list", flag.ContinueOnError)
		tenant := fs.String("tenant", "", "only this tenant's keys")
		platform := fs.Bool("platform", false, "only platform keys")
		all := fs.Bool("all", false, "include revoked keys")
		scope := fs.String("scope", "", "only keys that carry this scope")
		if err := fs.Parse(args[1:]); err != nil || fs.NArg() > 0 {
			return errUsage
		}
		_, pool, err := repoAndDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		keys, err := console.ListKeys(ctx, pool, console.KeyFilter{TenantID: *tenant, PlatformOnly: *platform,
			IncludeRevoked: *all, Scope: *scope})
		if err != nil {
			return err
		}
		for _, k := range keys {
			fmt.Println(keyLine(k))
		}
		fmt.Printf("%d key(s)\n", len(keys))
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
		k, err := console.GetKey(ctx, pool, args[1])
		if errors.Is(err, console.ErrNotFound) {
			return fmt.Errorf("no key %s", args[1])
		}
		if err != nil {
			return err
		}
		owner := k.TenantID
		if owner == "" {
			owner = "platform"
		}
		fmt.Printf("key        %s (%s)\n", k.ID, k.Name)
		fmt.Printf("owner      %s\n", owner)
		fmt.Printf("scopes     %s\n", strings.Join(k.Scopes, ", "))
		if k.Description != "" {
			fmt.Printf("about      %s\n", k.Description)
		}
		fmt.Printf("created    %s\n", k.CreatedAt.UTC().Format(time.RFC3339))
		if k.LastUsedAt != nil {
			fmt.Printf("last used  %s (%s)\n", fmtTime(k.LastUsedAt), k.LastMethod)
		} else {
			fmt.Println("last used  never")
		}
		if k.RevokedAt != nil {
			fmt.Printf("revoked    %s  %s\n", fmtTime(k.RevokedAt), k.RevokeNote)
		}
		return nil
	case "create":
		fs := flag.NewFlagSet("keys create", flag.ContinueOnError)
		tenant := fs.String("tenant", "", "the tenant the key acts for (none: a platform key)")
		scopes := fs.String("scopes", "", "comma-separated scopes (relayctl keys scopes-list)")
		description := fs.String("description", "", "what the key is for")
		if err := fs.Parse(args[1:]); err != nil || fs.NArg() > 0 || *scopes == "" {
			return errUsage
		}
		c, cctx, done, err := consoleClient(ctx)
		if err != nil {
			return err
		}
		defer done()
		created, err := c.CreateKey(cctx, &relayv1.CreateKeyRequest{TenantId: *tenant, Scopes: splitList(*scopes),
			Description: *description})
		if err != nil {
			return err
		}
		fmt.Printf("key %s: %s\n", created.GetKey().GetId(), strings.Join(created.GetKey().GetScopes(), ", "))
		fmt.Printf("secret (shown once): %s\n", created.GetSecret())
		return nil
	case "scopes":
		if len(args) < 3 {
			return errUsage
		}
		fs := flag.NewFlagSet("keys scopes", flag.ContinueOnError)
		note := fs.String("note", "", "why (for the audit trail)")
		if err := fs.Parse(args[3:]); err != nil || fs.NArg() > 0 {
			return errUsage
		}
		c, cctx, done, err := consoleClient(ctx)
		if err != nil {
			return err
		}
		defer done()
		k, err := c.SetKeyScopes(cctx, &relayv1.SetKeyScopesRequest{KeyId: args[1], Scopes: splitList(args[2]),
			Note: *note})
		if err != nil {
			return err
		}
		fmt.Printf("key %s: %s\n", k.GetId(), strings.Join(k.GetScopes(), ", "))
		return nil
	case "revoke":
		if len(args) < 2 {
			return errUsage
		}
		fs := flag.NewFlagSet("keys revoke", flag.ContinueOnError)
		note := fs.String("note", "", "why (for the audit trail)")
		if err := fs.Parse(args[2:]); err != nil || fs.NArg() > 0 {
			return errUsage
		}
		c, cctx, done, err := consoleClient(ctx)
		if err != nil {
			return err
		}
		defer done()
		k, err := c.RevokeKey(cctx, &relayv1.RevokeKeyRequest{KeyId: args[1], Note: *note})
		if err != nil {
			return err
		}
		fmt.Printf("key %s revoked at %s\n", k.GetId(), k.GetRevokeTime().AsTime().UTC().Format(time.RFC3339))
		return nil
	case "roll":
		if len(args) < 2 {
			return errUsage
		}
		fs := flag.NewFlagSet("keys roll", flag.ContinueOnError)
		note := fs.String("note", "", "why (for the audit trail)")
		if err := fs.Parse(args[2:]); err != nil || fs.NArg() > 0 {
			return errUsage
		}
		_, pool, err := repoAndDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		var next console.Key
		var secret string
		err = store.InTx(ctx, pool, func(tx *store.Tx) error {
			var err error
			next, secret, err = console.RollKey(ctx, tx, args[1], *note)
			return err
		})
		if err != nil {
			return err
		}
		fmt.Printf("key %s replaces %s (revoked): %s\n", next.ID, args[1], strings.Join(next.Scopes, ", "))
		fmt.Printf("secret (shown once): %s\n", secret)
		return nil
	case "stale":
		fs := flag.NewFlagSet("keys stale", flag.ContinueOnError)
		days := fs.Int("days", 90, "unused for at least this many days")
		if err := fs.Parse(args[1:]); err != nil || fs.NArg() > 0 || *days <= 0 {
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
		keys, err := console.StaleKeys(ctx, pool, now.AddDate(0, 0, -*days))
		if err != nil {
			return err
		}
		for _, k := range keys {
			fmt.Println(keyLine(k))
		}
		fmt.Printf("%d key(s) unused for %d days or more\n", len(keys), *days)
		return nil
	case "scopes-list":
		for _, info := range console.Scopes() {
			who := "tenant or platform"
			if info.PlatformOnly {
				who = "platform only"
			}
			fmt.Printf("%-22s %-18s %s\n", info.Scope, who, console.ScopeDescription(info))
		}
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
		return printHistory(ctx, pool, "key", args[1])
	}
	return errUsage
}

func keyLine(k console.Key) string {
	owner := k.TenantID
	if owner == "" {
		owner = "(platform)"
	}
	state := "live"
	if k.RevokedAt != nil {
		state = "revoked " + k.RevokedAt.UTC().Format("2006-01-02")
	}
	used := "never used"
	if k.LastUsedAt != nil {
		used = "used " + k.LastUsedAt.UTC().Format("2006-01-02")
	}
	return fmt.Sprintf("%-18s %-20s %-16s %-14s %s", k.ID, owner, state, used, strings.Join(k.Scopes, ","))
}

// splitList splits a comma-separated flag value, dropping empty items.
func splitList(s string) []string {
	var out []string
	for _, item := range strings.Split(s, ",") {
		if item = strings.TrimSpace(item); item != "" {
			out = append(out, item)
		}
	}
	return out
}
