package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"os"
	"time"

	"github.com/google/uuid"
	"google.golang.org/genproto/googleapis/rpc/errdetails"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/types/known/timestamppb"

	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/internal/importer"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// relayctl import: history backfills through Events.Import (ADR 0017), and the list of imports.

func init() {
	register("import", command{cmdImport,
		"import (file --tenant T --file EVENTS.jsonl [--id ID] [--batch N] | list [--tenant T] | show ID | note ID TEXT)"})
}

// importLine is one line of an import file: {"type": ..., "occurred_at": RFC 3339, "data": {...}}.
type importLine struct {
	Type          string          `json:"type"`
	OccurredAt    time.Time       `json:"occurred_at"`
	Data          json.RawMessage `json:"data"`
	CorrelationID string          `json:"correlation_id"`
}

func cmdImport(ctx context.Context, args []string) error {
	if len(args) == 0 {
		return errUsage
	}
	switch args[0] {
	case "file":
		fs := flag.NewFlagSet("import file", flag.ContinueOnError)
		tenant := fs.String("tenant", "", "the tenant the events are for")
		file := fs.String("file", "", "JSON lines: type, occurred_at, data")
		id := fs.String("id", "", "the import id (default: a new one; give the same id to resume)")
		size := fs.Int("batch", importer.MaxBatch, "events per Import call")
		if err := fs.Parse(args[1:]); err != nil || fs.NArg() > 0 || *tenant == "" || *file == "" ||
			*size <= 0 || *size > importer.MaxBatch {
			return errUsage
		}
		if *id == "" {
			*id = importer.NewImportID()
		}
		return importFile(ctx, *tenant, *file, *id, *size)
	case "list":
		fs := flag.NewFlagSet("import list", flag.ContinueOnError)
		tenant := fs.String("tenant", "", "only this tenant's imports")
		if err := fs.Parse(args[1:]); err != nil || fs.NArg() > 0 {
			return errUsage
		}
		_, pool, err := repoAndDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		imports, err := importer.List(ctx, pool, *tenant, 200)
		if err != nil {
			return err
		}
		now, err := clock.Read(ctx, pool)
		if err != nil {
			return err
		}
		for _, i := range imports {
			state := "running"
			if i.Idle(now) {
				state = "idle"
			}
			fmt.Printf("%-20s %-18s %8d event(s) in %4d batch(es)  %s..%s  %s  %s\n", i.ID, i.TenantID, i.Events, i.Batches,
				fmtDay(i.FirstOccurred), fmtDay(i.LastOccurred), state, i.Note)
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
		i, err := importer.Get(ctx, pool, args[1])
		if errors.Is(err, store.ErrNotFound) {
			return fmt.Errorf("no import %s", args[1])
		}
		if err != nil {
			return err
		}
		fmt.Printf("import      %s\ntenant      %s\nevents      %d in %d batch(es)\nhistory     %s .. %s\n", i.ID,
			i.TenantID, i.Events, i.Batches, fmtTime(i.FirstOccurred), fmtTime(i.LastOccurred))
		fmt.Printf("started     %s\nlast batch  %s\n", i.StartedAt.UTC().Format(time.RFC3339),
			i.LastBatchAt.UTC().Format(time.RFC3339))
		if i.Note != "" {
			fmt.Printf("note        %s\n", i.Note)
		}
		return nil
	case "note":
		if len(args) != 3 {
			return errUsage
		}
		_, pool, err := repoAndDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		return store.InTx(ctx, pool, func(tx *store.Tx) error { return importer.Annotate(ctx, tx, args[1], args[2]) })
	}
	return errUsage
}

func fmtDay(t *time.Time) string {
	if t == nil {
		return "-"
	}
	return t.UTC().Format("2006-01-02")
}

// importFile sends a JSON-lines file in batches, waiting out the pace the API reports. A batch is
// resent with the same request id, so an interrupted run can be repeated with the same --id
// without storing anything twice for the batches that went through.
func importFile(ctx context.Context, tenant, path, id string, size int) error {
	repo, err := repoRoot("")
	if err != nil {
		return err
	}
	loadEnv(repo)
	conn, cctx, err := apiConn(ctx)
	if err != nil {
		return err
	}
	defer conn.Close()
	client := relayv1.NewEventsClient(conn)
	f, err := os.Open(path)
	if err != nil {
		return err
	}
	defer f.Close()
	scanner := bufio.NewScanner(f)
	scanner.Buffer(make([]byte, 0, 1<<20), importer.MaxPayload+4096)
	var batch []*relayv1.Event
	stored, line := 0, 0
	send := func() error {
		if len(batch) == 0 {
			return nil
		}
		// The request id is derived from the import id and the batch's first line, so a rerun of the
		// same file with the same --id repeats the same requests.
		reqID := uuid.NewSHA1(uuid.NameSpaceURL, []byte(fmt.Sprintf("%s#%d", id, line-len(batch)))).String()
		for {
			rctx := metadata.AppendToOutgoingContext(cctx, "x-relay-request-id", reqID)
			resp, err := client.Import(rctx, &relayv1.ImportRequest{Events: batch, ImportId: id})
			if err == nil {
				stored += len(resp.GetEventIds())
				batch = batch[:0]
				fmt.Printf("\r%s: %d event(s) stored", id, stored)
				return nil
			}
			wait, paced := retryDelay(err)
			if !paced {
				return fmt.Errorf("batch ending at line %d: %w", line, err)
			}
			if !clock.Sleep(ctx, wait) {
				return ctx.Err()
			}
		}
	}
	for scanner.Scan() {
		line++
		if len(scanner.Bytes()) == 0 {
			continue
		}
		var in importLine
		if err := json.Unmarshal(scanner.Bytes(), &in); err != nil {
			return fmt.Errorf("%s:%d: %w", path, line, err)
		}
		data := string(in.Data)
		if data == "" {
			data = "{}"
		}
		batch = append(batch, &relayv1.Event{TenantId: tenant, Type: in.Type, PayloadJson: data,
			OccurredAt: timestamppb.New(in.OccurredAt), CorrelationId: in.CorrelationID})
		if len(batch) == size {
			if err := send(); err != nil {
				return err
			}
		}
	}
	if err := scanner.Err(); err != nil {
		return err
	}
	if err := send(); err != nil {
		return err
	}
	fmt.Printf("\r%s: %d event(s) stored for %s\n", id, stored, tenant)
	return nil
}

// retryDelay reads the wait from a RESOURCE_EXHAUSTED error's RetryInfo.
func retryDelay(err error) (time.Duration, bool) {
	st, ok := status.FromError(err)
	if !ok || st.Code() != codes.ResourceExhausted {
		return 0, false
	}
	for _, d := range st.Details() {
		if ri, ok := d.(*errdetails.RetryInfo); ok && ri.GetRetryDelay() != nil {
			return ri.GetRetryDelay().AsDuration(), true
		}
	}
	return time.Second, true
}
