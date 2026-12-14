package api

import (
	"context"
	"encoding/json"
	"regexp"

	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/internal/auth"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/apierr"
	"relaybox.invalid/relay/pkg/clock"
)

type events struct {
	relayv1.UnimplementedEventsServer
	s *Server
}

// An event type is lower-case, dot-separated words: "invoice.paid".
var eventType = regexp.MustCompile(`^[a-z0-9_]+(\.[a-z0-9_]+)*$`)

func (h *events) Ingest(ctx context.Context, req *relayv1.IngestRequest) (*relayv1.IngestResponse, error) {
	in := req.GetEvent()
	tenant, err := auth.Tenant(ctx, "event.tenant_id", in.GetTenantId())
	if err != nil {
		return nil, err
	}
	if !eventType.MatchString(in.GetType()) {
		return nil, apierr.Invalid("event.type", "%q is not lower-case, dot-separated words", in.GetType())
	}
	payload := in.GetPayloadJson()
	if payload == "" {
		payload = "{}"
	}
	if !json.Valid([]byte(payload)) {
		return nil, apierr.Invalid("event.payload_json", "not JSON")
	}
	if len(payload) > 256<<10 {
		return nil, apierr.Invalid("event.payload_json", "larger than 256 KiB")
	}
	tx := store.TxFrom(ctx)
	if _, err := store.GetTenant(ctx, tx, tenant); err != nil {
		return nil, notFound(err, "tenant", tenant)
	}
	now := clock.Now()
	occurred := now
	if in.GetOccurredAt() != nil {
		occurred = in.GetOccurredAt().AsTime()
	}
	e := store.Event{ID: newID("evt_"), TenantID: tenant, Type: in.GetType(), Payload: []byte(payload),
		OccurredAt: occurred, IngestedAt: now, Source: in.GetSource(), CorrelationID: in.GetCorrelationId()}
	if err := store.InsertEvent(ctx, tx, e); err != nil {
		return nil, err
	}
	return &relayv1.IngestResponse{EventId: e.ID}, nil
}
