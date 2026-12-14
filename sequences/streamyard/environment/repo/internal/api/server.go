// Package api is the read API (sy-api, ADR 0010): JSON over HTTP on SY_API_ADDR
// (127.0.0.1:8300), read-only, for the dashboards and customer service. docs/api.md is its
// reference.
//
// Every response is a JSON object. Errors are {"error": {"code": "...", "message": "..."}} with
// the HTTP status. Times are RFC 3339 in UTC; money is minor units with a currency (ADR 0007).
// Lists take ?limit= (default 100, at most 1000).
package api

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"streamyard/pkg/stores"
)

// Server serves the API.
type Server struct {
	Pool *pgxpool.Pool
	Dir  *stores.Directory
	Log  *slog.Logger
	mux  *http.ServeMux
}

// New returns a server with every route registered.
func New(pool *pgxpool.Pool, dir *stores.Directory, log *slog.Logger) *Server {
	s := &Server{Pool: pool, Dir: dir, Log: log, mux: http.NewServeMux()}
	s.routes()
	s.routesExtra()
	return s
}

func (s *Server) routes() {
	s.handle("GET /healthz", s.health)
	s.handle("GET /v1/orders/{id}", s.getOrder)
	s.handle("GET /v1/orders/{id}/refunds", s.orderRefunds)
	s.handle("GET /v1/orders/{id}/payments", s.orderPayments)
	s.handle("GET /v1/stores", s.listStores)
	s.handle("GET /v1/stores/{id}", s.getStore)
	s.handle("GET /v1/stores/{id}/orders", s.storeOrders)
	s.handle("GET /v1/stores/{id}/days", s.storeDays)
	s.handle("GET /v1/skus/{sku}/orders", s.skuOrders)
	s.handle("GET /v1/warehouses", s.listWarehouses)
	s.handle("GET /v1/dead-letters", s.deadLetters)
	s.handle("GET /v1/finance/exports", s.financeExports)
}

// ServeHTTP implements http.Handler.
func (s *Server) ServeHTTP(w http.ResponseWriter, r *http.Request) { s.mux.ServeHTTP(w, r) }

type handlerFunc func(r *http.Request) (any, error)

// apiError is an error with an HTTP status and a code.
type apiError struct {
	status  int
	code    string
	message string
}

func (e *apiError) Error() string { return e.message }

func notFound(format string, a ...any) error {
	return &apiError{http.StatusNotFound, "not_found", fmt.Sprintf(format, a...)}
}

func badRequest(format string, a ...any) error {
	return &apiError{http.StatusBadRequest, "bad_request", fmt.Sprintf(format, a...)}
}

func (s *Server) handle(pattern string, h handlerFunc) {
	s.mux.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		ctx, cancel := context.WithTimeout(r.Context(), 30*time.Second)
		defer cancel()
		start := time.Now()
		body, err := h(r.WithContext(ctx))
		status := http.StatusOK
		if err != nil {
			var ae *apiError
			if !errors.As(err, &ae) {
				s.Log.Error("request failed", "path", r.URL.Path, "err", err)
				ae = &apiError{http.StatusInternalServerError, "internal", "internal error"}
			}
			status = ae.status
			body = map[string]any{"error": map[string]string{"code": ae.code, "message": ae.message}}
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(status)
		enc := json.NewEncoder(w)
		enc.SetIndent("", "  ")
		_ = enc.Encode(body)
		s.Log.Debug("request", "method", r.Method, "path", r.URL.Path, "status", status, "ms", time.Since(start).Milliseconds())
	})
}

func (s *Server) health(r *http.Request) (any, error) {
	if err := s.Pool.Ping(r.Context()); err != nil {
		return nil, &apiError{http.StatusServiceUnavailable, "unavailable", "database unreachable"}
	}
	return map[string]string{"status": "ok"}, nil
}

// limit reads ?limit=.
func limit(r *http.Request) (int, error) {
	v := r.URL.Query().Get("limit")
	if v == "" {
		return 100, nil
	}
	n, err := strconv.Atoi(v)
	if err != nil || n <= 0 {
		return 0, badRequest("limit must be a positive integer")
	}
	if n > 1000 {
		n = 1000
	}
	return n, nil
}

// timeParam reads an RFC 3339 time or a date (taken in UTC) from the query.
func timeParam(r *http.Request, name string, def time.Time) (time.Time, error) {
	v := strings.TrimSpace(r.URL.Query().Get(name))
	if v == "" {
		return def, nil
	}
	if t, err := time.Parse(time.RFC3339, v); err == nil {
		return t.UTC(), nil
	}
	if t, err := time.Parse(time.DateOnly, v); err == nil {
		return t, nil
	}
	return time.Time{}, badRequest("%s must be an RFC 3339 time or a date", name)
}
