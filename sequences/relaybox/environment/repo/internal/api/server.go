// Package api is relay-api: the gRPC services of api/relay/v1. Every call passes the auth
// interceptor (internal/auth: registry entry, key, scope), then the idempotency interceptor
// (internal/idem), then its handler here. Handlers of idempotent rpcs run in the interceptor's
// transaction (store.TxFrom); the others open their own with store.InTx when they write.
package api

import (
	"context"
	"errors"
	"log"
	"strconv"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
	"google.golang.org/grpc"
	"google.golang.org/protobuf/types/known/timestamppb"

	apidef "relaybox.invalid/relay/api"
	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/internal/auth"
	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/internal/idem"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/apierr"
)

// Server holds what the handlers share.
type Server struct {
	Pool   *pgxpool.Pool
	Sender *delivery.Sender
	// Usage records when each key was last used (nil: not recorded).
	Usage *auth.UsageRecorder
}

// GRPC builds the gRPC server with its interceptors and every service.
func (s *Server) GRPC() (*grpc.Server, error) {
	reg, err := auth.LoadRegistry(apidef.RPCRegistry)
	if err != nil {
		return nil, err
	}
	g := grpc.NewServer(grpc.ChainUnaryInterceptor(
		logErrors,
		auth.Interceptor(s.Pool, reg),
		auth.UsageInterceptor(s.Usage),
		idem.Interceptor(s.Pool, reg),
	))
	relayv1.RegisterSubscriptionsServer(g, &subscriptions{s: s})
	relayv1.RegisterEndpointsServer(g, &endpoints{s: s})
	relayv1.RegisterEventsServer(g, &events{s: s})
	relayv1.RegisterAdminServer(g, &admin{s: s})
	relayv1.RegisterConsoleServer(g, &consoleAPI{s: s})
	relayv1.RegisterMeterServer(g, &meterAPI{s: s})
	relayv1.RegisterAuditExportServer(g, &auditExportAPI{s: s})
	return g, nil
}

// logErrors logs what is hidden from callers as "internal error".
var logErrors grpc.UnaryServerInterceptor = func(ctx context.Context, req any, info *grpc.UnaryServerInfo,
	handler grpc.UnaryHandler) (any, error) {
	resp, err := handler(ctx, req)
	if err != nil {
		if mapped := apierr.Internal(err); mapped != err {
			log.Printf("%s: %v", info.FullMethod, err)
			return nil, mapped
		}
	}
	return resp, err
}

// newID makes an object id: prefix and 24 hex digits.
func newID(prefix string) string {
	return prefix + strings.ReplaceAll(uuid.NewString(), "-", "")[:24]
}

func ts(t time.Time) *timestamppb.Timestamp {
	if t.IsZero() {
		return nil
	}
	return timestamppb.New(t)
}

// notFound maps store.ErrNotFound to NotFound.
func notFound(err error, kind, id string) error {
	if errors.Is(err, store.ErrNotFound) {
		return apierr.NotFound(kind, id)
	}
	return err
}

// page reads a page size (default 50, at most 500) and a page token (the last id or seq seen).
func page(size int32, token string) (int, string) {
	n := int(size)
	if n <= 0 {
		n = 50
	}
	if n > 500 {
		n = 500
	}
	return n, token
}

func strconvItoa(n int64) string { return strconv.FormatInt(n, 10) }

func seqToken(token string) int64 {
	n, _ := strconv.ParseInt(token, 10, 64)
	return n
}
