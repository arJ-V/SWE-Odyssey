// Package portal is relay-portal (ADR 0019): the HTTP/JSON API behind the customer dashboard.
// A tenant configures its endpoints and subscriptions, sends a test request to an endpoint, and
// sees what was sent: the message log (its events and what became of each delivery) and the
// attempt viewer (each attempt of a delivery, and the request as it was made, with every value a
// customer may keep a credential in redacted, ADR 0008).
//
// The portal writes through the same store functions as the gRPC API, so every change it makes is
// versioned and recorded in the outbox (ADR 0001) exactly like one made through the API, and the
// workers pick it up the same way. Callers authenticate with one of the tenant's API keys that
// carries portal:access; a platform key is refused (operators use relayctl and the console).
package portal

import (
	"context"
	"encoding/json"
	"errors"
	"log"
	"net/http"
	"runtime/debug"
	"strings"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/metrics"
)

// Scope is the scope a key needs for the portal.
const Scope = "portal:access"

// Sender sends one request (delivery.Sender; tests replace it).
type Sender interface {
	Send(ctx context.Context, r delivery.Request) delivery.Result
}

// Server serves the portal API.
type Server struct {
	Pool   *pgxpool.Pool
	Sender Sender
	// AllowedOrigins are the dashboard origins a browser may call from (CORS); empty: none.
	AllowedOrigins []string
	// Limiter limits requests per key; nil: DefaultLimits.
	Limiter *Limiter
	Logf    func(format string, args ...any)
}

var (
	requestsTotal = metrics.Default.Counter("relay_portal_requests_total", "Portal API requests.")
	errorsTotal   = metrics.Default.Counter("relay_portal_errors_total", "Portal API requests answered 5xx.")
	refusedTotal  = metrics.Default.Counter("relay_portal_refused_total", "Portal API requests refused (401, 403, 429).")
)

func (s *Server) logf(format string, args ...any) {
	if s.Logf != nil {
		s.Logf(format, args...)
		return
	}
	log.Printf(format, args...)
}

// Handler is the portal API: every route under /v1, behind authentication, CORS and recovery.
func (s *Server) Handler() http.Handler {
	if s.Limiter == nil {
		s.Limiter = NewLimiter(DefaultLimits)
	}
	mux := http.NewServeMux()
	route := func(pattern string, h handler) { mux.Handle(pattern, s.authed(h)) }

	route("GET /v1/me", s.me)
	route("GET /v1/usage", s.usage)
	route("GET /v1/keys", s.keys)
	route("GET /v1/audit-sinks", s.auditSinks)

	route("GET /v1/endpoints", s.listEndpoints)
	route("POST /v1/endpoints", s.createEndpoint)
	route("GET /v1/endpoints/{id}", s.getEndpoint)
	route("PATCH /v1/endpoints/{id}", s.updateEndpoint)
	route("GET /v1/endpoints/{id}/breaker", s.endpointBreaker)
	route("POST /v1/endpoints/{id}/test", s.sendTest)
	route("GET /v1/endpoints/{id}/tests", s.listTests)
	route("GET /v1/endpoints/{id}/deliveries", s.endpointDeliveries)
	route("GET /v1/event-types", s.eventTypes)
	route("GET /v1/endpoints/{id}/health", s.endpointHealth)

	route("GET /v1/subscriptions", s.listSubscriptions)
	route("POST /v1/subscriptions", s.createSubscription)
	route("GET /v1/subscriptions/{id}", s.getSubscription)
	route("PATCH /v1/subscriptions/{id}", s.updateSubscription)
	route("DELETE /v1/subscriptions/{id}", s.deleteSubscription)

	route("GET /v1/messages", s.listMessages)
	route("GET /v1/messages/{id}", s.getMessage)
	route("GET /v1/deliveries/{id}", s.getDelivery)

	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, r *http.Request) {
		if err := s.Pool.Ping(r.Context()); err != nil {
			http.Error(w, "database: "+err.Error(), http.StatusServiceUnavailable)
			return
		}
		w.WriteHeader(http.StatusNoContent)
	})
	return s.recovered(s.cors(mux))
}

// caller is who a request is from.
type caller struct {
	Key    store.APIKey
	Tenant string
}

type callerKey struct{}

func callerFrom(ctx context.Context) caller {
	c, _ := ctx.Value(callerKey{}).(caller)
	return c
}

// handler is a portal route: it returns the value to write as JSON with status, or an error.
type handler func(w http.ResponseWriter, r *http.Request) (int, any, error)

// authed authenticates the caller, rate-limits it, runs h and writes its answer.
func (s *Server) authed(h handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requestsTotal.Inc()
		secret, ok := strings.CutPrefix(r.Header.Get("Authorization"), "Bearer ")
		if !ok || secret == "" {
			refusedTotal.Inc()
			writeProblem(w, &Problem{Status: http.StatusUnauthorized, Title: "unauthenticated",
				Detail: "send Authorization: Bearer <API key>"})
			return
		}
		key, err := store.KeyBySecret(r.Context(), s.Pool, secret)
		if errors.Is(err, store.ErrNotFound) {
			refusedTotal.Inc()
			writeProblem(w, &Problem{Status: http.StatusUnauthorized, Title: "unauthenticated",
				Detail: "unknown or revoked key"})
			return
		}
		if err != nil {
			s.internal(w, r, err)
			return
		}
		if key.TenantID == "" || !key.HasScope(Scope) {
			refusedTotal.Inc()
			writeProblem(w, &Problem{Status: http.StatusForbidden, Title: "forbidden",
				Detail: "the portal needs a tenant's key with " + Scope})
			return
		}
		if wait, ok := s.Limiter.Allow(key.ID, clock.Real()); !ok {
			refusedTotal.Inc()
			w.Header().Set("Retry-After", retryAfterHeader(wait))
			writeProblem(w, &Problem{Status: http.StatusTooManyRequests, Title: "rate limited",
				Detail: "too many requests for this key; retry after " + wait.Round(time.Second).String()})
			return
		}
		ctx := context.WithValue(r.Context(), callerKey{}, caller{Key: key, Tenant: key.TenantID})
		r = r.WithContext(ctx)
		status, body, err := h(w, r)
		if err != nil {
			var p *Problem
			if errors.As(err, &p) {
				writeProblem(w, p)
				return
			}
			if errors.Is(err, store.ErrNotFound) {
				writeProblem(w, &Problem{Status: http.StatusNotFound, Title: "not found"})
				return
			}
			s.internal(w, r, err)
			return
		}
		if status == http.StatusNoContent {
			w.WriteHeader(status)
			return
		}
		writeJSON(w, status, body)
	})
}

func (s *Server) internal(w http.ResponseWriter, r *http.Request, err error) {
	errorsTotal.Inc()
	s.logf("portal %s %s: %v", r.Method, r.URL.Path, err)
	writeProblem(w, &Problem{Status: http.StatusInternalServerError, Title: "internal error"})
}

// recovered turns a panic into a 500 and logs it with the stack.
func (s *Server) recovered(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		defer func() {
			if v := recover(); v != nil {
				errorsTotal.Inc()
				s.logf("portal %s %s: panic: %v\n%s", r.Method, r.URL.Path, v, debug.Stack())
				writeProblem(w, &Problem{Status: http.StatusInternalServerError, Title: "internal error"})
			}
		}()
		next.ServeHTTP(w, r)
	})
}

// cors answers the dashboard's preflight requests and marks responses for allowed origins.
func (s *Server) cors(next http.Handler) http.Handler {
	allowed := map[string]bool{}
	for _, o := range s.AllowedOrigins {
		allowed[strings.TrimRight(o, "/")] = true
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		origin := r.Header.Get("Origin")
		if origin != "" && allowed[origin] {
			h := w.Header()
			h.Set("Access-Control-Allow-Origin", origin)
			h.Set("Vary", "Origin")
			h.Set("Access-Control-Allow-Headers", "Authorization, Content-Type")
			h.Set("Access-Control-Allow-Methods", "GET, POST, PATCH, DELETE")
			h.Set("Access-Control-Max-Age", "600")
			if r.Method == http.MethodOptions {
				w.WriteHeader(http.StatusNoContent)
				return
			}
		} else if r.Method == http.MethodOptions {
			w.WriteHeader(http.StatusForbidden)
			return
		}
		next.ServeHTTP(w, r)
	})
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	enc := json.NewEncoder(w)
	enc.SetEscapeHTML(false)
	_ = enc.Encode(v)
}

// decode reads a JSON body of at most 64 KiB into v, refusing unknown fields.
func decode(r *http.Request, v any) error {
	if ct := r.Header.Get("Content-Type"); ct != "" && !strings.HasPrefix(ct, "application/json") {
		return &Problem{Status: http.StatusUnsupportedMediaType, Title: "unsupported media type",
			Detail: "send application/json"}
	}
	dec := json.NewDecoder(http.MaxBytesReader(nil, r.Body, 64<<10))
	dec.DisallowUnknownFields()
	if err := dec.Decode(v); err != nil {
		return &Problem{Status: http.StatusBadRequest, Title: "invalid body", Detail: err.Error()}
	}
	return nil
}
