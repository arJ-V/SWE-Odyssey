package api

import (
	"context"
	"errors"

	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/internal/auth"
	"relaybox.invalid/relay/internal/console"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/apierr"
)

// The console's tenants and API keys (ADR 0011). Keys are managed only with platform keys
// (keys:admin is a platform-only scope), and a key's secret leaves the API once, in CreatedKey.

func consoleTenantPB(t console.TenantDetail) *relayv1.ConsoleTenant {
	out := &relayv1.ConsoleTenant{Id: t.ID, Name: t.Name, Plan: t.Plan, HasQuota: t.HasQuota, Weight: int32(t.Weight),
		KeyCount: int32(t.Keys), EndpointCount: int32(t.Endpoints), CreateTime: ts(t.CreatedAt)}
	if t.ExpeditedUntil != nil {
		out.ExpeditedUntil = ts(*t.ExpeditedUntil)
	}
	return out
}

func apiKeyPB(k console.Key) *relayv1.ApiKey {
	out := &relayv1.ApiKey{Id: k.ID, TenantId: k.TenantID, Scopes: k.Scopes, Description: k.Description,
		CreateTime: ts(k.CreatedAt)}
	if k.RevokedAt != nil {
		out.RevokeTime = ts(*k.RevokedAt)
	}
	if k.LastUsedAt != nil {
		out.LastUsedTime = ts(*k.LastUsedAt)
	}
	return out
}

func (h *consoleAPI) ListTenants(ctx context.Context, req *relayv1.ListTenantsRequest) (*relayv1.ListTenantsResponse, error) {
	size, token := page(req.GetPageSize(), req.GetPageToken())
	tenants, next, err := console.ListTenants(ctx, h.s.Pool, console.TenantFilter{Plan: req.GetPlan(), After: token,
		Limit: size})
	if err != nil {
		return nil, err
	}
	out := &relayv1.ListTenantsResponse{NextPageToken: next}
	for _, t := range tenants {
		out.Tenants = append(out.Tenants, consoleTenantPB(t))
	}
	return out, nil
}

func (h *consoleAPI) GetTenant(ctx context.Context, req *relayv1.GetTenantRequest) (*relayv1.ConsoleTenant, error) {
	if req.GetTenantId() == "" {
		return nil, apierr.Invalid("tenant_id", "required")
	}
	t, err := console.GetTenantDetail(ctx, h.s.Pool, req.GetTenantId())
	if err != nil {
		return nil, notFound(err, "tenant", req.GetTenantId())
	}
	return consoleTenantPB(t), nil
}

// keyError maps the console's key errors: a missing key or tenant is NotFound, a revoked key a
// failed precondition, anything else from validation an InvalidArgument on field.
func keyError(err error, field, id string) error {
	switch {
	case err == nil:
		return nil
	case errors.Is(err, console.ErrRevoked):
		return apierr.FailedPrecondition("key %s is revoked", id)
	}
	return invalid(err, field, "key", id)
}

func (h *consoleAPI) CreateKey(ctx context.Context, req *relayv1.CreateKeyRequest) (*relayv1.CreatedKey, error) {
	k, secret, err := console.CreateKey(ctx, store.TxFrom(ctx), console.KeySpec{TenantID: req.GetTenantId(),
		Description: req.GetDescription(), Scopes: req.GetScopes()})
	if errors.Is(err, store.ErrNotFound) {
		return nil, apierr.NotFound("tenant", req.GetTenantId())
	}
	if err != nil {
		return nil, keyError(err, "scopes", "")
	}
	return &relayv1.CreatedKey{Key: apiKeyPB(k), Secret: secret}, nil
}

func (h *consoleAPI) ListKeys(ctx context.Context, req *relayv1.ListKeysRequest) (*relayv1.ListKeysResponse, error) {
	keys, err := console.ListKeys(ctx, h.s.Pool, console.KeyFilter{TenantID: req.GetTenantId(),
		IncludeRevoked: req.GetIncludeRevoked()})
	if err != nil {
		return nil, err
	}
	out := &relayv1.ListKeysResponse{}
	for _, k := range keys {
		out.Keys = append(out.Keys, apiKeyPB(k))
	}
	return out, nil
}

func (h *consoleAPI) SetKeyScopes(ctx context.Context, req *relayv1.SetKeyScopesRequest) (*relayv1.ApiKey, error) {
	if req.GetKeyId() == "" {
		return nil, apierr.Invalid("key_id", "required")
	}
	if req.GetKeyId() == auth.KeyFrom(ctx).ID {
		// A key that narrows its own scopes can lock its operator out mid-change.
		return nil, apierr.FailedPrecondition("a key cannot change its own scopes; use another platform key")
	}
	k, err := console.SetKeyScopes(ctx, store.TxFrom(ctx), req.GetKeyId(), req.GetScopes(), req.GetNote())
	if err != nil {
		return nil, keyError(err, "scopes", req.GetKeyId())
	}
	return apiKeyPB(k), nil
}

func (h *consoleAPI) RevokeKey(ctx context.Context, req *relayv1.RevokeKeyRequest) (*relayv1.ApiKey, error) {
	if req.GetKeyId() == "" {
		return nil, apierr.Invalid("key_id", "required")
	}
	if req.GetKeyId() == auth.KeyFrom(ctx).ID {
		return nil, apierr.FailedPrecondition("a key cannot revoke itself; use another platform key")
	}
	k, err := console.RevokeKey(ctx, store.TxFrom(ctx), req.GetKeyId(), req.GetNote())
	if err != nil {
		return nil, keyError(err, "key_id", req.GetKeyId())
	}
	return apiKeyPB(k), nil
}
