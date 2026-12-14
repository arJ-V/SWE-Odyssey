package api

import (
	"context"
	"errors"

	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/internal/auditexport"
	"relaybox.invalid/relay/internal/auth"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/apierr"
)

// auditExportAPI serves the AuditExport service (ADR 0013) from internal/auditexport. A tenant's
// key manages its own sinks (audit:write; reading them, audit:read); a platform key names the
// tenant. The token is shown once, in CreatedSink.
type auditExportAPI struct {
	relayv1.UnimplementedAuditExportServer
	s *Server
}

func sinkPB(s auditexport.Sink) *relayv1.AuditSink {
	out := &relayv1.AuditSink{Id: s.ID, TenantId: s.TenantID, Url: s.URL, Format: s.Format, Aggregates: s.Aggregates,
		AckedSeq: s.AckedSeq, LastError: s.LastError, CreateTime: ts(s.CreatedAt)}
	if s.LastAckAt != nil {
		out.LastAckTime = ts(*s.LastAckAt)
	}
	if s.DeletedAt != nil {
		out.DeleteTime = ts(*s.DeletedAt)
	}
	return out
}

func (h *auditExportAPI) CreateSink(ctx context.Context, req *relayv1.CreateSinkRequest) (*relayv1.CreatedSink, error) {
	in := req.GetSink()
	tenant, err := auth.Tenant(ctx, "sink.tenant_id", in.GetTenantId())
	if err != nil {
		return nil, err
	}
	sink, token, err := auditexport.Create(ctx, store.TxFrom(ctx), auditexport.Spec{TenantID: tenant, URL: in.GetUrl(),
		Format: in.GetFormat(), Aggregates: in.GetAggregates()})
	switch {
	case errors.Is(err, store.ErrNotFound):
		return nil, apierr.NotFound("tenant", tenant)
	case err != nil:
		return nil, apierr.Invalid("sink", "%v", err)
	}
	return &relayv1.CreatedSink{Sink: sinkPB(sink), Token: token}, nil
}

func (h *auditExportAPI) ListSinks(ctx context.Context, req *relayv1.ListSinksRequest) (*relayv1.ListSinksResponse, error) {
	tenant := req.GetTenantId()
	if auth.KeyFrom(ctx).TenantID != "" {
		var err error
		if tenant, err = auth.Tenant(ctx, "tenant_id", tenant); err != nil {
			return nil, err
		}
	}
	sinks, err := auditexport.List(ctx, h.s.Pool, tenant, false)
	if err != nil {
		return nil, err
	}
	out := &relayv1.ListSinksResponse{}
	for _, s := range sinks {
		out.Sinks = append(out.Sinks, sinkPB(s))
	}
	return out, nil
}

func (h *auditExportAPI) GetSink(ctx context.Context, req *relayv1.GetSinkRequest) (*relayv1.AuditSink, error) {
	s, err := auditexport.Get(ctx, h.s.Pool, req.GetId())
	if err != nil {
		return nil, notFound(err, "sink", req.GetId())
	}
	if err := auth.Owns(ctx, s.TenantID); err != nil {
		return nil, err
	}
	return sinkPB(s), nil
}

func (h *auditExportAPI) DeleteSink(ctx context.Context, req *relayv1.DeleteSinkRequest) (*relayv1.AuditSink, error) {
	var out *relayv1.AuditSink
	err := store.InTx(ctx, h.s.Pool, func(tx *store.Tx) error {
		s, err := auditexport.Get(ctx, tx, req.GetId())
		if err != nil {
			return notFound(err, "sink", req.GetId())
		}
		if err := auth.Owns(ctx, s.TenantID); err != nil {
			return err
		}
		s, err = auditexport.Delete(ctx, tx, req.GetId())
		if err != nil {
			return err
		}
		out = sinkPB(s)
		return nil
	})
	return out, err
}
