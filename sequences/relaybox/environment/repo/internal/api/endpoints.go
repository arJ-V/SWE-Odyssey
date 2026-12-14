package api

import (
	"context"
	"net/url"

	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/internal/auth"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/apierr"
)

type endpoints struct {
	relayv1.UnimplementedEndpointsServer
	s *Server
}

func toEndpoint(e store.Endpoint) *relayv1.Endpoint {
	return &relayv1.Endpoint{Id: e.ID, TenantId: e.TenantID, Url: e.URL, RetryTier: e.RetryTier,
		Description: e.Description, Disabled: e.Disabled, Version: e.Version, SecretKeyId: e.SecretKeyID,
		CreateTime: ts(e.CreatedAt), UpdateTime: ts(e.UpdatedAt)}
}

func checkURL(field, raw string) error {
	u, err := url.Parse(raw)
	if err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.Host == "" {
		return apierr.Invalid(field, "not an http(s) URL")
	}
	return nil
}

func checkTier(ctx context.Context, q store.Querier, field, tier string) error {
	var exists bool
	if err := q.QueryRow(ctx, `SELECT EXISTS (SELECT 1 FROM retry_tiers WHERE name = $1)`, tier).Scan(&exists); err != nil {
		return err
	}
	if !exists {
		return apierr.Invalid(field, "no retry tier %q", tier)
	}
	return nil
}

func (h *endpoints) CreateEndpoint(ctx context.Context, req *relayv1.CreateEndpointRequest) (*relayv1.CreateEndpointResponse, error) {
	in := req.GetEndpoint()
	tenant, err := auth.Tenant(ctx, "endpoint.tenant_id", in.GetTenantId())
	if err != nil {
		return nil, err
	}
	if err := checkURL("endpoint.url", in.GetUrl()); err != nil {
		return nil, err
	}
	if len(in.GetDescription()) > 500 {
		return nil, apierr.Invalid("endpoint.description", "longer than 500 bytes")
	}
	tier := in.GetRetryTier()
	if tier == "" {
		tier = "standard"
	}
	tx := store.TxFrom(ctx)
	if err := checkTier(ctx, tx, "endpoint.retry_tier", tier); err != nil {
		return nil, err
	}
	if _, err := store.GetTenant(ctx, tx, tenant); err != nil {
		return nil, notFound(err, "tenant", tenant)
	}
	secret := store.NewSecret()
	ep, err := store.CreateEndpoint(ctx, tx, store.Endpoint{ID: newID("ep_"), TenantID: tenant, URL: in.GetUrl(),
		RetryTier: tier, Description: in.GetDescription(), Disabled: in.GetDisabled()}, secret)
	if err != nil {
		return nil, err
	}
	return &relayv1.CreateEndpointResponse{Endpoint: toEndpoint(ep), Secret: secret}, nil
}

func (h *endpoints) GetEndpoint(ctx context.Context, req *relayv1.GetEndpointRequest) (*relayv1.Endpoint, error) {
	ep, err := store.GetEndpoint(ctx, h.s.Pool, req.GetId())
	if err != nil {
		return nil, notFound(err, "endpoint", req.GetId())
	}
	if err := auth.Owns(ctx, ep.TenantID); err != nil {
		return nil, err
	}
	return toEndpoint(ep), nil
}

func (h *endpoints) ListEndpoints(ctx context.Context, req *relayv1.ListEndpointsRequest) (*relayv1.ListEndpointsResponse, error) {
	tenant, err := auth.Tenant(ctx, "tenant_id", req.GetTenantId())
	if err != nil {
		return nil, err
	}
	limit, after := page(req.GetPageSize(), req.GetPageToken())
	eps, err := store.ListEndpoints(ctx, h.s.Pool, tenant, after, limit)
	if err != nil {
		return nil, err
	}
	resp := &relayv1.ListEndpointsResponse{}
	for _, e := range eps {
		resp.Endpoints = append(resp.Endpoints, toEndpoint(e))
	}
	if len(eps) == limit {
		resp.NextPageToken = eps[len(eps)-1].ID
	}
	return resp, nil
}

func (h *endpoints) UpdateEndpoint(ctx context.Context, req *relayv1.UpdateEndpointRequest) (*relayv1.Endpoint, error) {
	in, mask := req.GetEndpoint(), req.GetUpdateMask()
	if in.GetId() == "" {
		return nil, apierr.Invalid("endpoint.id", "required")
	}
	columns, err := maskColumns(mask, endpointPaths)
	if err != nil {
		return nil, err
	}
	var out store.Endpoint
	err = store.InTx(ctx, h.s.Pool, func(tx *store.Tx) error {
		cur, err := store.GetEndpoint(ctx, tx, in.GetId())
		if err != nil {
			return notFound(err, "endpoint", in.GetId())
		}
		if err := auth.Owns(ctx, cur.TenantID); err != nil {
			return err
		}
		next := cur
		if masked(mask, "url") {
			if err := checkURL("endpoint.url", in.GetUrl()); err != nil {
				return err
			}
			next.URL = in.GetUrl()
		}
		if masked(mask, "retry_tier") {
			if err := checkTier(ctx, tx, "endpoint.retry_tier", in.GetRetryTier()); err != nil {
				return err
			}
			next.RetryTier = in.GetRetryTier()
		}
		if masked(mask, "description") {
			next.Description = in.GetDescription()
		}
		if masked(mask, "disabled") {
			next.Disabled = in.GetDisabled()
		}
		out, err = store.UpdateEndpoint(ctx, tx, next, columns)
		return err
	})
	if err != nil {
		return nil, err
	}
	return toEndpoint(out), nil
}
