package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"strings"
	"time"

	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/internal/auditexport"
	"relaybox.invalid/relay/internal/store"
)

// relayctl audit-export: tenants' SIEM sinks (ADR 0013). Create and delete go through the
// AuditExport API (relay-api must run) as key-ops; relay-audit-export ships; reads come from the
// database.

func init() {
	register("audit-export", command{cmdAuditExport,
		"audit-export (sinks [--tenant T] [--deleted] | create --tenant T --url U [--format jsonl|cef] [--aggregates A,...] | " +
			"delete SINK | show SINK | batches SINK)"})
}

func cmdAuditExport(ctx context.Context, args []string) error {
	if len(args) == 0 {
		return errUsage
	}
	switch args[0] {
	case "sinks":
		fs := flag.NewFlagSet("audit-export sinks", flag.ContinueOnError)
		tenant := fs.String("tenant", "", "only this tenant's sinks")
		deleted := fs.Bool("deleted", false, "include deleted sinks")
		if err := fs.Parse(args[1:]); err != nil || fs.NArg() > 0 {
			return errUsage
		}
		_, pool, err := repoAndDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		sinks, err := auditexport.List(ctx, pool, *tenant, *deleted)
		if err != nil {
			return err
		}
		var head int64
		if err := pool.QueryRow(ctx, `SELECT COALESCE(max(seq), 0) FROM audit_log`).Scan(&head); err != nil {
			return err
		}
		for _, s := range sinks {
			fmt.Println(sinkLine(s))
		}
		fmt.Printf("%d sink(s); audit_log at seq %d\n", len(sinks), head)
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
		s, err := auditexport.Get(ctx, pool, args[1])
		if errors.Is(err, store.ErrNotFound) {
			return fmt.Errorf("no sink %s", args[1])
		}
		if err != nil {
			return err
		}
		var behind int64
		if err := pool.QueryRow(ctx, `SELECT count(*) FROM audit_log WHERE tenant_id = $1 AND seq > $2`, s.TenantID,
			s.AckedSeq).Scan(&behind); err != nil {
			return err
		}
		fmt.Printf("sink      %s (%s)\ntenant    %s\nurl       %s\n", s.ID, s.Format, s.TenantID, s.URL)
		if len(s.Aggregates) > 0 {
			fmt.Printf("only      %s\n", strings.Join(s.Aggregates, ", "))
		}
		fmt.Printf("acked     seq %d (%d entries of the tenant after it)\n", s.AckedSeq, behind)
		if s.LastAckAt != nil {
			fmt.Printf("last ack  %s\n", fmtTime(s.LastAckAt))
		}
		if s.Failures > 0 {
			fmt.Printf("failing   %d time(s) in a row: %s (last try %s)\n", s.Failures, s.LastError, fmtTime(s.LastTryAt))
		}
		if s.DeletedAt != nil {
			fmt.Printf("deleted   %s\n", fmtTime(s.DeletedAt))
		}
		return nil
	case "batches":
		if len(args) != 2 {
			return errUsage
		}
		_, pool, err := repoAndDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		batches, err := auditexport.Batches(ctx, pool, args[1], 100)
		if err != nil {
			return err
		}
		for _, b := range batches {
			fmt.Printf("%s  seq %d..%d  %4d entries  %-15s %3d  %s\n", b.SentAt.UTC().Format(time.RFC3339), b.FirstSeq,
				b.LastSeq, b.Entries, b.Outcome, b.Status, b.Instance)
		}
		return nil
	case "create":
		fs := flag.NewFlagSet("audit-export create", flag.ContinueOnError)
		tenant := fs.String("tenant", "", "the tenant")
		u := fs.String("url", "", "the SIEM's https URL")
		format := fs.String("format", "jsonl", "jsonl or cef")
		aggregates := fs.String("aggregates", "", "only these aggregates (comma-separated)")
		if err := fs.Parse(args[1:]); err != nil || fs.NArg() > 0 || *tenant == "" || *u == "" {
			return errUsage
		}
		conn, cctx, err := apiConn(ctx)
		if err != nil {
			return err
		}
		defer conn.Close()
		created, err := relayv1.NewAuditExportClient(conn).CreateSink(withRequestID(cctx), &relayv1.CreateSinkRequest{
			Sink: &relayv1.AuditSink{TenantId: *tenant, Url: *u, Format: *format, Aggregates: splitList(*aggregates)}})
		if err != nil {
			return err
		}
		fmt.Printf("sink %s for %s: %s (%s)\n", created.GetSink().GetId(), *tenant, *u, *format)
		fmt.Printf("token (shown once; the SIEM verifies batches with it): %s\n", created.GetToken())
		return nil
	case "delete":
		if len(args) != 2 {
			return errUsage
		}
		conn, cctx, err := apiConn(ctx)
		if err != nil {
			return err
		}
		defer conn.Close()
		s, err := relayv1.NewAuditExportClient(conn).DeleteSink(cctx, &relayv1.DeleteSinkRequest{Id: args[1]})
		if err != nil {
			return err
		}
		fmt.Printf("sink %s deleted (acknowledged up to seq %d)\n", s.GetId(), s.GetAckedSeq())
		return nil
	}
	return errUsage
}

func sinkLine(s auditexport.Sink) string {
	state := "ok"
	switch {
	case s.DeletedAt != nil:
		state = "deleted"
	case s.Failures > 0:
		state = fmt.Sprintf("failing x%d", s.Failures)
	}
	return fmt.Sprintf("%-22s %-18s %-5s acked %-10d %-12s %s", s.ID, s.TenantID, s.Format, s.AckedSeq, state, s.URL)
}
