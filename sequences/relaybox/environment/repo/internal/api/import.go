package api

import (
	"context"
	"errors"
	"os"
	"strconv"
	"sync"

	"google.golang.org/genproto/googleapis/rpc/errdetails"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/types/known/durationpb"

	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/internal/auth"
	"relaybox.invalid/relay/internal/importer"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/apierr"
)

// Events.Import (ADR 0017): history backfills, stored and fanned out like Ingest's events but paced
// per import. A batch over its import's pace is refused whole with RESOURCE_EXHAUSTED and a
// RetryInfo detail saying when it would fit; `relayctl import file` and the SDKs' importers wait
// that long and resend the same batch with the same request id.

var (
	importerOnce sync.Once
	sharedImport *importer.Importer
)

// importPacing reads RELAY_IMPORT_RATE and RELAY_IMPORT_BURST (events per second, bucket size).
func importPacing() importer.Pacing {
	p := importer.DefaultPacing
	if v, err := strconv.ParseFloat(os.Getenv("RELAY_IMPORT_RATE"), 64); err == nil && v > 0 {
		p.Rate = v
	}
	if v, err := strconv.ParseFloat(os.Getenv("RELAY_IMPORT_BURST"), 64); err == nil && v >= importer.MaxBatch {
		p.Burst = v
	}
	return p
}

func (s *Server) importer() *importer.Importer {
	importerOnce.Do(func() { sharedImport = importer.New(importPacing()) })
	return sharedImport
}

func (h *events) Import(ctx context.Context, req *relayv1.ImportRequest) (*relayv1.ImportResponse, error) {
	var tenant string
	batch := make([]importer.Event, 0, len(req.GetEvents()))
	for i, in := range req.GetEvents() {
		t, err := auth.Tenant(ctx, "events.tenant_id", in.GetTenantId())
		if err != nil {
			return nil, err
		}
		if i > 0 && t != tenant {
			return nil, apierr.Invalid("events", "one import batch is one tenant's")
		}
		tenant = t
		e := importer.Event{Type: in.GetType(), Payload: in.GetPayloadJson(), Source: in.GetSource(),
			CorrelationID: in.GetCorrelationId()}
		if in.GetOccurredAt() != nil {
			e.OccurredAt = in.GetOccurredAt().AsTime()
		}
		batch = append(batch, e)
	}
	if len(batch) == 0 {
		return nil, apierr.Invalid("events", "empty batch")
	}
	tx := store.TxFrom(ctx)
	if _, err := store.GetTenant(ctx, tx, tenant); err != nil {
		return nil, notFound(err, "tenant", tenant)
	}
	res, err := h.s.importer().Store(ctx, tx, tenant, req.GetImportId(), batch)
	var fe *importer.FieldError
	var paced *importer.PacedError
	switch {
	case errors.As(err, &fe):
		field := fe.Field
		if fe.Index >= 0 {
			field = "events[" + strconv.Itoa(fe.Index) + "]." + fe.Field
		}
		return nil, apierr.Invalid(field, "%s", fe.Msg)
	case errors.As(err, &paced):
		st := status.New(codes.ResourceExhausted, paced.Error())
		if detailed, derr := st.WithDetails(&errdetails.RetryInfo{RetryDelay: durationpb.New(paced.RetryAfter)}); derr == nil {
			st = detailed
		}
		return nil, st.Err()
	case errors.Is(err, importer.ErrOtherTenant):
		return nil, apierr.PermissionDenied("import %s belongs to another tenant", req.GetImportId())
	case err != nil:
		return nil, err
	}
	return &relayv1.ImportResponse{EventIds: res.EventIDs, ImportId: res.ImportID}, nil
}
