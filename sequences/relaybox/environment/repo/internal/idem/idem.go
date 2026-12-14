// Package idem is the API's second interceptor: it makes the rpcs the registry marks
// `idempotent: true` safe to repeat (ADR 0005).
//
// The caller names each call with x-relay-request-id. The interceptor opens the transaction,
// runs the handler in it (handlers take it with store.TxFrom and never begin their own), and
// stores the response in idempotency_keys in the same transaction, for 24 hours of platform
// time; sealed (pkg/sealbox) when the registry says sealed_response, which a response with a
// secret field needs. A repeated call with the same key, rpc and request id gets the stored
// response and changes nothing.
package idem

import (
	"context"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"google.golang.org/grpc"
	"google.golang.org/grpc/metadata"
	"google.golang.org/protobuf/proto"
	"google.golang.org/protobuf/reflect/protoreflect"
	"google.golang.org/protobuf/reflect/protoregistry"

	"relaybox.invalid/relay/internal/auth"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/apierr"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/sealbox"
)

// RequestIDHeader names a call of an idempotent rpc.
const RequestIDHeader = "x-relay-request-id"

// Retention is how long a response is kept (platform time).
const Retention = 24 * time.Hour

// Interceptor runs idempotent rpcs in a stored transaction.
func Interceptor(pool *pgxpool.Pool, reg *auth.Registry) grpc.UnaryServerInterceptor {
	return func(ctx context.Context, req any, info *grpc.UnaryServerInfo, handler grpc.UnaryHandler) (any, error) {
		entry, _ := reg.Lookup(info.FullMethod)
		if !entry.Idempotent {
			return handler(ctx, req)
		}
		md, _ := metadata.FromIncomingContext(ctx)
		ids := md.Get(RequestIDHeader)
		if len(ids) == 0 || ids[0] == "" {
			return nil, apierr.Invalid(RequestIDHeader, "required for %s (an idempotent rpc)", info.FullMethod)
		}
		key, requestID := auth.KeyFrom(ctx), ids[0]
		tenant := key.TenantID
		if tenant == "" {
			tenant = "-"
		}
		row := key.ID + ":" + info.FullMethod + ":" + requestID

		tx, err := store.Begin(ctx, pool)
		if err != nil {
			return nil, apierr.Internal(err)
		}
		defer tx.Rollback(ctx) //nolint:errcheck
		// Calls with the same id wait for each other.
		if _, err := tx.Exec(ctx, `SELECT pg_advisory_xact_lock(hashtextextended($1, 0))`, row); err != nil {
			return nil, apierr.Internal(err)
		}
		var plain, sealed []byte
		err = tx.QueryRow(ctx, `SELECT response, response_sealed FROM idempotency_keys
			WHERE key_id = $1 AND rpc = $2 AND request_id = $3 AND expires_at > $4`,
			key.ID, info.FullMethod, requestID, clock.Now()).Scan(&plain, &sealed)
		if err == nil {
			return replay(info.FullMethod, tenant, row, plain, sealed)
		}
		if err != pgx.ErrNoRows {
			return nil, apierr.Internal(err)
		}

		resp, err := handler(store.WithTx(ctx, tx), req)
		if err != nil {
			return nil, err
		}
		raw, err := proto.Marshal(resp.(proto.Message))
		if err != nil {
			return nil, apierr.Internal(err)
		}
		var stored, storedSealed []byte
		if entry.SealedResponse {
			sealKey, err := sealbox.Key()
			if err != nil {
				return nil, apierr.Internal(err)
			}
			if storedSealed, err = sealbox.Seal(sealKey, "idempotency_keys", tenant, row, raw); err != nil {
				return nil, apierr.Internal(err)
			}
		} else {
			stored = raw
		}
		now := clock.Now()
		if _, err := tx.Exec(ctx, `INSERT INTO idempotency_keys (key_id, rpc, request_id, tenant_id, response,
				response_sealed, created_at, expires_at)
			VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
			ON CONFLICT (key_id, rpc, request_id) DO UPDATE SET response = EXCLUDED.response,
				response_sealed = EXCLUDED.response_sealed, created_at = EXCLUDED.created_at,
				expires_at = EXCLUDED.expires_at`,
			key.ID, info.FullMethod, requestID, key.TenantID, stored, storedSealed, now, now.Add(Retention)); err != nil {
			return nil, apierr.Internal(err)
		}
		if err := tx.Commit(ctx); err != nil {
			return nil, apierr.Internal(err)
		}
		return resp, nil
	}
}

func replay(fullMethod, tenant, row string, plain, sealed []byte) (any, error) {
	raw := plain
	if sealed != nil {
		sealKey, err := sealbox.Key()
		if err != nil {
			return nil, apierr.Internal(err)
		}
		if raw, err = sealbox.Open(sealKey, "idempotency_keys", tenant, row, sealed); err != nil {
			return nil, apierr.Internal(err)
		}
	}
	msg, err := responseFor(fullMethod)
	if err != nil {
		return nil, apierr.Internal(err)
	}
	if err := proto.Unmarshal(raw, msg); err != nil {
		return nil, apierr.Internal(err)
	}
	return msg, nil
}

// responseFor makes an empty response message of an rpc, from the generated descriptors.
func responseFor(fullMethod string) (proto.Message, error) {
	name := protoreflect.FullName(fullMethod[1:])
	// "/relay.v1.Events/Ingest" -> "relay.v1.Events.Ingest"
	for i := len(name) - 1; i >= 0; i-- {
		if name[i] == '/' {
			name = name[:i] + "." + name[i+1:]
			break
		}
	}
	desc, err := protoregistry.GlobalFiles.FindDescriptorByName(name)
	if err != nil {
		return nil, err
	}
	method, ok := desc.(protoreflect.MethodDescriptor)
	if !ok {
		return nil, fmt.Errorf("%s is not a method", name)
	}
	mt, err := protoregistry.GlobalTypes.FindMessageByName(method.Output().FullName())
	if err != nil {
		return nil, err
	}
	return mt.New().Interface(), nil
}
