package api

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5/pgconn"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"

	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/internal/auth"
	"relaybox.invalid/relay/internal/breaker"
	"relaybox.invalid/relay/internal/console"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/apierr"
	"relaybox.invalid/relay/pkg/clock"
)

// consoleAPI is the Console service: the operator console (ADR 0011), over internal/console.
type consoleAPI struct {
	relayv1.UnimplementedConsoleServer
	s *Server
}

func planPB(p console.Plan) *relayv1.Plan {
	return &relayv1.Plan{Name: p.Name, Weight: int32(p.Weight), Description: p.Description, CreateTime: ts(p.CreatedAt)}
}

func quotaPB(q console.Quota) *relayv1.TenantQuota {
	out := &relayv1.TenantQuota{TenantId: q.TenantID, Plan: q.Plan, HasQuota: q.HasQuota, Weight: int32(q.Weight),
		MaxInFlight: int32(q.MaxInFlight)}
	if q.ExpeditedUntil != nil {
		out.ExpeditedUntil = ts(*q.ExpeditedUntil)
	}
	if q.UpdatedAt != nil {
		out.UpdateTime = ts(*q.UpdatedAt)
	}
	return out
}

func policyPB(p breaker.Policy) *relayv1.BreakerPolicy {
	return &relayv1.BreakerPolicy{EndpointId: p.EndpointID, TripOn: p.TripOn, Until: ts(p.Until), Note: p.Note,
		SetBy: p.SetBy, SetTime: ts(p.SetAt)}
}

// invalid turns a console validation error into InvalidArgument, and a missing row into NotFound.
func invalid(err error, field, kind, id string) error {
	var pgErr *pgconn.PgError
	switch {
	case err == nil:
		return nil
	case errors.Is(err, store.ErrNotFound):
		return apierr.NotFound(kind, id)
	case errors.As(err, &pgErr):
		return err
	}
	return apierr.Violations(apierr.Violation{Field: field, Description: err.Error()})
}

func (h *consoleAPI) ListPlans(ctx context.Context, _ *relayv1.ListPlansRequest) (*relayv1.ListPlansResponse, error) {
	plans, err := console.ListPlans(ctx, h.s.Pool)
	if err != nil {
		return nil, err
	}
	out := &relayv1.ListPlansResponse{}
	for _, p := range plans {
		out.Plans = append(out.Plans, planPB(p))
	}
	return out, nil
}

func (h *consoleAPI) CreatePlan(ctx context.Context, req *relayv1.CreatePlanRequest) (*relayv1.Plan, error) {
	in := req.GetPlan()
	p, err := console.CreatePlan(ctx, store.TxFrom(ctx), console.Plan{Name: in.GetName(), Weight: int(in.GetWeight()),
		Description: in.GetDescription()})
	var pgErr *pgconn.PgError
	if errors.As(err, &pgErr) && pgErr.Code == "23505" {
		return nil, status.Errorf(codes.AlreadyExists, "plan %q exists", in.GetName())
	}
	if err != nil {
		return nil, invalid(err, "plan", "plan", in.GetName())
	}
	return planPB(p), nil
}

func (h *consoleAPI) ListQuotas(ctx context.Context, _ *relayv1.ListQuotasRequest) (*relayv1.ListQuotasResponse, error) {
	quotas, err := console.ListQuotas(ctx, h.s.Pool)
	if err != nil {
		return nil, err
	}
	out := &relayv1.ListQuotasResponse{}
	for _, q := range quotas {
		if auth.Owns(ctx, q.TenantID) == nil {
			out.Quotas = append(out.Quotas, quotaPB(q))
		}
	}
	return out, nil
}

func (h *consoleAPI) tenant(ctx context.Context, id string) error {
	if _, err := store.GetTenant(ctx, store.TxFrom(ctx), id); err != nil {
		return notFound(err, "tenant", id)
	}
	return auth.Owns(ctx, id)
}

func (h *consoleAPI) SetQuota(ctx context.Context, req *relayv1.SetQuotaRequest) (*relayv1.TenantQuota, error) {
	if err := h.tenant(ctx, req.GetTenantId()); err != nil {
		return nil, err
	}
	q, err := console.SetQuota(ctx, store.TxFrom(ctx), req.GetTenantId(), int(req.GetWeight()), int(req.GetMaxInFlight()))
	if err != nil {
		return nil, invalid(err, "weight", "tenant", req.GetTenantId())
	}
	return quotaPB(q), nil
}

func (h *consoleAPI) ExpediteTenant(ctx context.Context, req *relayv1.ExpediteTenantRequest) (*relayv1.TenantQuota, error) {
	if err := h.tenant(ctx, req.GetTenantId()); err != nil {
		return nil, err
	}
	if req.GetExpireTime() == nil {
		return nil, apierr.Violations(apierr.Violation{Field: "expire_time", Description: "required"})
	}
	q, err := console.Expedite(ctx, store.TxFrom(ctx), req.GetTenantId(), req.GetExpireTime().AsTime())
	if err != nil {
		return nil, invalid(err, "expire_time", "tenant quota", req.GetTenantId())
	}
	return quotaPB(q), nil
}

func (h *consoleAPI) ClearExpedite(ctx context.Context, req *relayv1.ClearExpediteRequest) (*relayv1.TenantQuota, error) {
	if err := h.tenant(ctx, req.GetTenantId()); err != nil {
		return nil, err
	}
	q, err := console.ClearExpedite(ctx, store.TxFrom(ctx), req.GetTenantId())
	if err != nil {
		return nil, invalid(err, "tenant_id", "tenant", req.GetTenantId())
	}
	return quotaPB(q), nil
}

func (h *consoleAPI) endpoint(ctx context.Context, q store.Querier, id string) error {
	ep, err := store.GetEndpoint(ctx, q, id)
	if err != nil {
		return notFound(err, "endpoint", id)
	}
	return auth.Owns(ctx, ep.TenantID)
}

func (h *consoleAPI) GetBreakerPolicy(ctx context.Context, req *relayv1.GetBreakerPolicyRequest) (*relayv1.BreakerPolicy, error) {
	if err := h.endpoint(ctx, h.s.Pool, req.GetEndpointId()); err != nil {
		return nil, err
	}
	p, ok, err := breaker.GetPolicy(ctx, h.s.Pool, req.GetEndpointId())
	if err != nil {
		return nil, err
	}
	if !ok {
		return &relayv1.BreakerPolicy{EndpointId: req.GetEndpointId()}, nil
	}
	return policyPB(p), nil
}

func (h *consoleAPI) SetBreakerPolicy(ctx context.Context, req *relayv1.SetBreakerPolicyRequest) (*relayv1.BreakerPolicy, error) {
	in := req.GetPolicy()
	tx := store.TxFrom(ctx)
	if err := h.endpoint(ctx, tx, in.GetEndpointId()); err != nil {
		return nil, err
	}
	if in.GetUntil() == nil {
		return nil, apierr.Violations(apierr.Violation{Field: "policy.until", Description: "required"})
	}
	setBy := "console"
	if key := auth.KeyFrom(ctx); key.ID != "" {
		setBy = key.ID
	}
	p, err := console.SetBreakerPolicy(ctx, tx, breaker.Policy{EndpointID: in.GetEndpointId(), TripOn: in.GetTripOn(),
		Until: in.GetUntil().AsTime(), Note: in.GetNote(), SetBy: setBy})
	if err != nil {
		return nil, invalid(err, "policy", "endpoint", in.GetEndpointId())
	}
	return policyPB(p), nil
}

func (h *consoleAPI) ClearBreakerPolicy(ctx context.Context, req *relayv1.ClearBreakerPolicyRequest) (*relayv1.BreakerPolicy, error) {
	tx := store.TxFrom(ctx)
	if err := h.endpoint(ctx, tx, req.GetEndpointId()); err != nil {
		return nil, err
	}
	if err := console.ClearBreakerPolicy(ctx, tx, req.GetEndpointId()); err != nil {
		return nil, invalid(err, "endpoint_id", "endpoint", req.GetEndpointId())
	}
	return &relayv1.BreakerPolicy{EndpointId: req.GetEndpointId(), SetTime: ts(clock.Now())}, nil
}
