package api

import (
	"context"
	"errors"

	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/internal/auth"
	"relaybox.invalid/relay/internal/metering"
	"relaybox.invalid/relay/pkg/apierr"
	"relaybox.invalid/relay/pkg/clock"
)

// meterAPI serves the Meter service (ADR 0012) from internal/metering. A tenant's key reads its own
// usage; a platform key reads anyone's, and the exports.
type meterAPI struct {
	relayv1.UnimplementedMeterServer
	s *Server
}

func (h *meterAPI) GetUsage(ctx context.Context, req *relayv1.GetUsageRequest) (*relayv1.GetUsageResponse, error) {
	tenant := req.GetTenantId()
	if auth.KeyFrom(ctx).TenantID != "" {
		var err error
		if tenant, err = auth.Tenant(ctx, "tenant_id", tenant); err != nil {
			return nil, err
		}
	}
	from, to, err := metering.Range(req.GetFromDay(), req.GetToDay(), clock.Now())
	if errors.Is(err, metering.ErrRange) {
		return nil, apierr.Invalid("to_day", "%v", err)
	}
	if err != nil {
		return nil, apierr.Invalid("from_day", "%v", err)
	}
	days, err := metering.List(ctx, h.s.Pool, tenant, from, to)
	if err != nil {
		return nil, err
	}
	out := &relayv1.GetUsageResponse{}
	for _, d := range days {
		out.Days = append(out.Days, &relayv1.UsageDay{TenantId: d.Tenant, Day: d.Day.Format("2006-01-02"),
			FirstAttempts: d.FirstAttempts, Retries: d.Retries, Replays: d.Replays, Releases: d.Releases,
			Probes: d.Probes, PayloadBytes: d.PayloadBytes, Closed: d.Closed()})
	}
	return out, nil
}

func (h *meterAPI) ListUsageExports(ctx context.Context, req *relayv1.ListUsageExportsRequest) (*relayv1.ListUsageExportsResponse, error) {
	if auth.KeyFrom(ctx).TenantID != "" {
		return nil, apierr.PermissionDenied("usage exports are the platform's; a tenant's key reads GetUsage")
	}
	from, to, err := metering.Range(req.GetFromDay(), req.GetToDay(), clock.Now())
	if err != nil {
		return nil, apierr.Invalid("from_day", "%v", err)
	}
	exports, err := metering.ListExports(ctx, h.s.Pool, from, to)
	if err != nil {
		return nil, err
	}
	out := &relayv1.ListUsageExportsResponse{}
	for _, x := range exports {
		e := &relayv1.UsageExport{Id: x.ID, Day: x.Day.Format("2006-01-02"), Tenants: int32(x.Tenants),
			Dispatches: x.Dispatches, Checksum: x.Checksum}
		if x.ExportedAt != nil {
			e.ExportTime = ts(*x.ExportedAt)
		}
		if x.AckedAt != nil {
			e.AckTime = ts(*x.AckedAt)
		}
		out.Exports = append(out.Exports, e)
	}
	return out, nil
}
