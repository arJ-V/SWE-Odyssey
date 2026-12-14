package api

import (
	"context"
	"errors"
	"regexp"
	"strings"
	"time"

	"github.com/jackc/pgx/v5/pgconn"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"

	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/internal/auth"
	"relaybox.invalid/relay/internal/breaker"
	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/internal/worker"
	"relaybox.invalid/relay/pkg/apierr"
	"relaybox.invalid/relay/pkg/clock"
)

type admin struct {
	relayv1.UnimplementedAdminServer
	s *Server
}

var tenantID = regexp.MustCompile(`^t-[a-z0-9][a-z0-9-]{0,62}$`)

func (h *admin) CreateTenant(ctx context.Context, req *relayv1.CreateTenantRequest) (*relayv1.Tenant, error) {
	in := req.GetTenant()
	var vs []apierr.Violation
	if !tenantID.MatchString(in.GetId()) {
		vs = append(vs, apierr.Violation{Field: "tenant.id", Description: `"t-" and lower-case letters, digits or "-"`})
	}
	if strings.TrimSpace(in.GetName()) == "" {
		vs = append(vs, apierr.Violation{Field: "tenant.name", Description: "required"})
	}
	plan := in.GetPlan()
	validPlan, err := store.PlanExists(ctx, store.TxFrom(ctx), plan)
	if err != nil {
		return nil, err
	}
	if !validPlan || plan == "internal" {
		vs = append(vs, apierr.Violation{Field: "tenant.plan", Description: "one of the plans (relayctl plans list), not internal"})
	}
	if len(vs) > 0 {
		return nil, apierr.Violations(vs...)
	}
	t, err := store.CreateTenant(ctx, store.TxFrom(ctx), store.Tenant{ID: in.GetId(), Name: in.GetName(), Plan: plan})
	var pgErr *pgconn.PgError
	if errors.As(err, &pgErr) && pgErr.Code == "23505" {
		return nil, status.Errorf(codes.AlreadyExists, "tenant %q exists", in.GetId())
	}
	if err != nil {
		return nil, err
	}
	return &relayv1.Tenant{Id: t.ID, Name: t.Name, Plan: t.Plan, CreateTime: ts(t.CreatedAt)}, nil
}

func deliveryState(s string) relayv1.DeliveryState {
	return relayv1.DeliveryState(relayv1.DeliveryState_value["DELIVERY_STATE_"+strings.ToUpper(s)])
}

func toDelivery(d store.Delivery) *relayv1.Delivery {
	return &relayv1.Delivery{Id: d.ID, TenantId: d.TenantID, EventId: d.EventID, EventType: d.EventType,
		SubscriptionId: d.SubscriptionID, EndpointId: d.EndpointID, State: deliveryState(d.State),
		Attempt: int32(d.Attempt), NextAttemptTime: ts(d.NextAttemptAt), LastOutcome: d.LastOutcome,
		LastStatusCode: int32(d.LastStatus), CreateTime: ts(d.CreatedAt), UpdateTime: ts(d.UpdatedAt)}
}

func (h *admin) GetDelivery(ctx context.Context, req *relayv1.GetDeliveryRequest) (*relayv1.Delivery, error) {
	d, err := store.GetDelivery(ctx, h.s.Pool, req.GetId())
	if err != nil {
		return nil, notFound(err, "delivery", req.GetId())
	}
	if err := auth.Owns(ctx, d.TenantID); err != nil {
		return nil, err
	}
	return toDelivery(d), nil
}

func (h *admin) ListDeliveries(ctx context.Context, req *relayv1.ListDeliveriesRequest) (*relayv1.ListDeliveriesResponse, error) {
	tenant := req.GetTenantId()
	if key := auth.KeyFrom(ctx); key.TenantID != "" {
		var err error
		if tenant, err = auth.Tenant(ctx, "tenant_id", tenant); err != nil {
			return nil, err
		}
	}
	state := ""
	if req.GetState() != relayv1.DeliveryState_DELIVERY_STATE_UNSPECIFIED {
		state = strings.ToLower(strings.TrimPrefix(req.GetState().String(), "DELIVERY_STATE_"))
	}
	limit, token := page(req.GetPageSize(), req.GetPageToken())
	ds, err := store.ListDeliveries(ctx, h.s.Pool, store.DeliveryFilter{TenantID: tenant,
		SubscriptionID: req.GetSubscriptionId(), EndpointID: req.GetEndpointId(), State: state,
		AfterSeq: seqToken(token), Limit: limit})
	if err != nil {
		return nil, err
	}
	resp := &relayv1.ListDeliveriesResponse{}
	for _, d := range ds {
		resp.Deliveries = append(resp.Deliveries, toDelivery(d))
	}
	if len(ds) == limit {
		resp.NextPageToken = strconvItoa(ds[len(ds)-1].Seq)
	}
	return resp, nil
}

// ReplayDelivery sends a past delivery again, now, through the Sender, with the endpoint's
// current configuration (ADR 0003: a replay is exactly what the subscription would send now).
func (h *admin) ReplayDelivery(ctx context.Context, req *relayv1.ReplayDeliveryRequest) (*relayv1.ReplayDeliveryResponse, error) {
	d, err := store.GetDelivery(ctx, h.s.Pool, req.GetId())
	if err != nil {
		return nil, notFound(err, "delivery", req.GetId())
	}
	if err := auth.Owns(ctx, d.TenantID); err != nil {
		return nil, err
	}
	event, err := store.GetEvent(ctx, h.s.Pool, d.EventID)
	if err != nil {
		return nil, err
	}
	endpoint, err := worker.LoadEndpoint(ctx, h.s.Pool, d.EndpointID)
	if err != nil {
		return nil, err
	}
	started := clock.Now()
	res := h.s.Sender.Send(ctx, delivery.Request{DeliveryID: d.ID, EventID: event.ID, EventType: event.Type,
		Attempt: d.Attempt, URL: endpoint.URL, Secret: endpoint.Secret, Body: event.Payload, Replay: true})
	out := delivery.Classify(res)
	if err := store.RecordAttempt(ctx, h.s.Pool, store.Attempt{DeliveryID: d.ID, Attempt: d.Attempt, Kind: "replay",
		StartedAt: started, Outcome: string(out.Class), Status: out.Status, Error: out.Err, Duration: res.Duration,
		Worker: "relay-api"}); err != nil {
		return nil, err
	}
	return &relayv1.ReplayDeliveryResponse{StatusCode: int32(out.Status), Outcome: string(out.Class)}, nil
}

func (h *admin) GetBreaker(ctx context.Context, req *relayv1.GetBreakerRequest) (*relayv1.Breaker, error) {
	ep, err := store.GetEndpoint(ctx, h.s.Pool, req.GetEndpointId())
	if err != nil {
		return nil, notFound(err, "endpoint", req.GetEndpointId())
	}
	if err := auth.Owns(ctx, ep.TenantID); err != nil {
		return nil, err
	}
	b, err := breaker.Get(ctx, h.s.Pool, ep.ID)
	if err != nil {
		return nil, err
	}
	out := &relayv1.Breaker{EndpointId: ep.ID, Failures: int32(b.Failures), ConsecutiveOpens: int32(b.ConsecutiveOpens),
		State: relayv1.BreakerState(relayv1.BreakerState_value["BREAKER_STATE_"+strings.ToUpper(b.State)])}
	if b.OpenedAt != nil {
		out.OpenedAt = ts(*b.OpenedAt)
	}
	if b.ReopenAt != nil {
		out.ReopenAt = ts(*b.ReopenAt)
	}
	return out, nil
}

func (h *admin) setPaused(ctx context.Context, paused bool, reason string) (*relayv1.DispatchStatus, error) {
	err := store.InTx(ctx, h.s.Pool, func(tx *store.Tx) error {
		return store.SetDispatchPaused(ctx, tx, paused, reason)
	})
	if err != nil {
		return nil, err
	}
	return &relayv1.DispatchStatus{Paused: paused, Reason: reason}, nil
}

func (h *admin) PauseDispatch(ctx context.Context, req *relayv1.PauseDispatchRequest) (*relayv1.DispatchStatus, error) {
	return h.setPaused(ctx, true, req.GetReason())
}

func (h *admin) ResumeDispatch(ctx context.Context, _ *relayv1.ResumeDispatchRequest) (*relayv1.DispatchStatus, error) {
	return h.setPaused(ctx, false, "")
}

func (h *admin) ListAuditEntries(ctx context.Context, req *relayv1.ListAuditEntriesRequest) (*relayv1.ListAuditEntriesResponse, error) {
	tenant := req.GetTenantId()
	if key := auth.KeyFrom(ctx); key.TenantID != "" {
		var err error
		if tenant, err = auth.Tenant(ctx, "tenant_id", tenant); err != nil {
			return nil, err
		}
	}
	limit, token := page(req.GetPageSize(), req.GetPageToken())
	rows, err := h.s.Pool.Query(ctx, `SELECT seq, COALESCE(tenant_id, ''), kind, aggregate, aggregate_id, payload::text,
			recorded_at
		FROM audit_log
		WHERE ($1 = '' OR tenant_id = $1) AND ($2 = '' OR aggregate = $2) AND ($3 = '' OR aggregate_id = $3)
		  AND seq > $4
		ORDER BY seq LIMIT $5`, tenant, req.GetAggregate(), req.GetAggregateId(), seqToken(token), limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	resp := &relayv1.ListAuditEntriesResponse{}
	for rows.Next() {
		e := &relayv1.AuditEntry{}
		var recorded time.Time
		if err := rows.Scan(&e.Seq, &e.TenantId, &e.Kind, &e.Aggregate, &e.AggregateId, &e.PayloadJson, &recorded); err != nil {
			return nil, err
		}
		e.RecordTime = ts(recorded)
		resp.Entries = append(resp.Entries, e)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	if len(resp.Entries) == limit {
		resp.NextPageToken = strconvItoa(resp.Entries[len(resp.Entries)-1].Seq)
	}
	return resp, nil
}
