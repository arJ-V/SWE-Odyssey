package auth

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5/pgxpool"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/apierr"
)

// KeyHeader carries the caller's API key.
const KeyHeader = "x-relay-key"

type keyCtx struct{}

// Interceptor authenticates and authorizes every call.
func Interceptor(pool *pgxpool.Pool, reg *Registry) grpc.UnaryServerInterceptor {
	return func(ctx context.Context, req any, info *grpc.UnaryServerInfo, handler grpc.UnaryHandler) (any, error) {
		entry, ok := reg.Lookup(info.FullMethod)
		if !ok {
			return nil, status.Errorf(codes.PermissionDenied, "rpc %s has no registry entry", info.FullMethod)
		}
		md, _ := metadata.FromIncomingContext(ctx)
		secrets := md.Get(KeyHeader)
		if len(secrets) == 0 || secrets[0] == "" {
			return nil, status.Errorf(codes.Unauthenticated, "no %s", KeyHeader)
		}
		key, err := store.KeyBySecret(ctx, pool, secrets[0])
		if errors.Is(err, store.ErrNotFound) {
			return nil, status.Error(codes.Unauthenticated, "unknown or revoked key")
		}
		if err != nil {
			return nil, apierr.Internal(err)
		}
		if !key.HasScope(entry.Scope) {
			return nil, status.Errorf(codes.PermissionDenied, "key %s lacks scope %s for %s", key.ID, entry.Scope,
				info.FullMethod)
		}
		return handler(context.WithValue(ctx, keyCtx{}, key), req)
	}
}

// KeyFrom is the caller's key.
func KeyFrom(ctx context.Context) store.APIKey {
	key, _ := ctx.Value(keyCtx{}).(store.APIKey)
	return key
}

// Tenant is the tenant a call acts for: the tenant of a tenant's key (a request naming another
// is denied), or the one the request names for a platform key.
func Tenant(ctx context.Context, field, requested string) (string, error) {
	key := KeyFrom(ctx)
	switch {
	case key.TenantID == "" && requested == "":
		return "", apierr.Invalid(field, "required")
	case key.TenantID == "":
		return requested, nil
	case requested != "" && requested != key.TenantID:
		return "", status.Errorf(codes.PermissionDenied, "key %s belongs to tenant %s, not %s", key.ID, key.TenantID,
			requested)
	}
	return key.TenantID, nil
}

// Owns checks that the caller may act on an object of tenant owner.
func Owns(ctx context.Context, owner string) error {
	key := KeyFrom(ctx)
	if key.TenantID != "" && key.TenantID != owner {
		return status.Errorf(codes.PermissionDenied, "key %s belongs to tenant %s", key.ID, key.TenantID)
	}
	return nil
}
