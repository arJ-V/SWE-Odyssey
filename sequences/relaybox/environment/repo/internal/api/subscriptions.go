package api

import (
	"context"
	"errors"

	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/internal/auth"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/apierr"
)

type subscriptions struct {
	relayv1.UnimplementedSubscriptionsServer
	s *Server
}

func toSubscription(s store.Subscription) *relayv1.Subscription {
	return &relayv1.Subscription{Id: s.ID, TenantId: s.TenantID, EndpointId: s.EndpointID, Description: s.Description,
		Paused: s.Paused, Version: s.Version, CreateTime: ts(s.CreatedAt), UpdateTime: ts(s.UpdatedAt)}
}

// endpointOf checks that an endpoint exists and belongs to tenant.
func endpointOf(ctx context.Context, q store.Querier, field, tenant, id string) (store.Endpoint, error) {
	if id == "" {
		return store.Endpoint{}, apierr.Invalid(field, "required")
	}
	ep, err := store.GetEndpoint(ctx, q, id)
	if errors.Is(err, store.ErrNotFound) || (err == nil && ep.TenantID != tenant) {
		return store.Endpoint{}, apierr.Invalid(field, "no endpoint %q for tenant %s", id, tenant)
	}
	return ep, err
}

func (h *subscriptions) CreateSubscription(ctx context.Context, req *relayv1.CreateSubscriptionRequest) (*relayv1.Subscription, error) {
	in := req.GetSubscription()
	tenant, err := auth.Tenant(ctx, "subscription.tenant_id", in.GetTenantId())
	if err != nil {
		return nil, err
	}
	if len(in.GetDescription()) > 500 {
		return nil, apierr.Invalid("subscription.description", "longer than 500 bytes")
	}
	tx := store.TxFrom(ctx)
	ep, err := endpointOf(ctx, tx, "subscription.endpoint_id", tenant, in.GetEndpointId())
	if err != nil {
		return nil, err
	}
	sub, err := store.CreateSubscription(ctx, tx, store.Subscription{ID: newID("sub_"), TenantID: tenant,
		EndpointID: ep.ID, Description: in.GetDescription(), Paused: in.GetPaused()})
	if err != nil {
		return nil, err
	}
	return toSubscription(sub), nil
}

func (h *subscriptions) GetSubscription(ctx context.Context, req *relayv1.GetSubscriptionRequest) (*relayv1.Subscription, error) {
	sub, err := store.GetSubscription(ctx, h.s.Pool, req.GetId())
	if err != nil {
		return nil, notFound(err, "subscription", req.GetId())
	}
	if err := auth.Owns(ctx, sub.TenantID); err != nil {
		return nil, err
	}
	return toSubscription(sub), nil
}

func (h *subscriptions) ListSubscriptions(ctx context.Context, req *relayv1.ListSubscriptionsRequest) (*relayv1.ListSubscriptionsResponse, error) {
	tenant, err := auth.Tenant(ctx, "tenant_id", req.GetTenantId())
	if err != nil {
		return nil, err
	}
	limit, after := page(req.GetPageSize(), req.GetPageToken())
	subs, err := store.ListSubscriptions(ctx, h.s.Pool, tenant, after, limit)
	if err != nil {
		return nil, err
	}
	resp := &relayv1.ListSubscriptionsResponse{}
	for _, s := range subs {
		resp.Subscriptions = append(resp.Subscriptions, toSubscription(s))
	}
	if len(subs) == limit {
		resp.NextPageToken = subs[len(subs)-1].ID
	}
	return resp, nil
}

func (h *subscriptions) UpdateSubscription(ctx context.Context, req *relayv1.UpdateSubscriptionRequest) (*relayv1.Subscription, error) {
	in, mask := req.GetSubscription(), req.GetUpdateMask()
	if in.GetId() == "" {
		return nil, apierr.Invalid("subscription.id", "required")
	}
	columns, err := maskColumns(mask, subscriptionPaths)
	if err != nil {
		return nil, err
	}
	if len(in.GetDescription()) > 500 {
		return nil, apierr.Invalid("subscription.description", "longer than 500 bytes")
	}
	var out store.Subscription
	err = store.InTx(ctx, h.s.Pool, func(tx *store.Tx) error {
		cur, err := store.GetSubscription(ctx, tx, in.GetId())
		if err != nil {
			return notFound(err, "subscription", in.GetId())
		}
		if err := auth.Owns(ctx, cur.TenantID); err != nil {
			return err
		}
		next := cur
		if masked(mask, "description") {
			next.Description = in.GetDescription()
		}
		if masked(mask, "paused") {
			next.Paused = in.GetPaused()
		}
		if masked(mask, "endpoint_id") {
			ep, err := endpointOf(ctx, tx, "subscription.endpoint_id", cur.TenantID, in.GetEndpointId())
			if err != nil {
				return err
			}
			next.EndpointID = ep.ID
		}
		out, err = store.UpdateSubscription(ctx, tx, next, columns)
		return err
	})
	if err != nil {
		return nil, err
	}
	return toSubscription(out), nil
}

func (h *subscriptions) DeleteSubscription(ctx context.Context, req *relayv1.DeleteSubscriptionRequest) (*relayv1.DeleteSubscriptionResponse, error) {
	err := store.InTx(ctx, h.s.Pool, func(tx *store.Tx) error {
		cur, err := store.GetSubscription(ctx, tx, req.GetId())
		if err != nil {
			return notFound(err, "subscription", req.GetId())
		}
		if err := auth.Owns(ctx, cur.TenantID); err != nil {
			return err
		}
		return store.DeleteSubscription(ctx, tx, cur)
	})
	if err != nil {
		return nil, err
	}
	return &relayv1.DeleteSubscriptionResponse{}, nil
}
