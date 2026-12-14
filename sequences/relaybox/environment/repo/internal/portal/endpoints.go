package portal

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/google/uuid"

	"relaybox.invalid/relay/internal/breaker"
	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/internal/worker"
	"relaybox.invalid/relay/pkg/clock"
)

// Endpoints in the portal: what the API offers (create, read, update), the breaker's state, and a
// test request ("Send test event"), which goes through the Sender like any request (ADR 0003) and
// is recorded in portal_test_sends, not as a delivery.

// Endpoint is an endpoint as the portal shows it; never its secret.
type Endpoint struct {
	ID          string    `json:"id"`
	URL         string    `json:"url"`
	Description string    `json:"description"`
	RetryTier   string    `json:"retry_tier"`
	Disabled    bool      `json:"disabled"`
	Version     int64     `json:"version"`
	CreatedAt   time.Time `json:"created_at"`
	UpdatedAt   time.Time `json:"updated_at"`
}

func endpointJSON(e store.Endpoint) Endpoint {
	return Endpoint{ID: e.ID, URL: e.URL, Description: e.Description, RetryTier: e.RetryTier, Disabled: e.Disabled,
		Version: e.Version, CreatedAt: e.CreatedAt, UpdatedAt: e.UpdatedAt}
}

// ownEndpoint reads one of the caller's endpoints; another tenant's is "not found".
func ownEndpoint(ctx context.Context, q store.Querier, id string) (store.Endpoint, error) {
	e, err := store.GetEndpoint(ctx, q, id)
	if errors.Is(err, store.ErrNotFound) || (err == nil && e.TenantID != callerFrom(ctx).Tenant) {
		return store.Endpoint{}, notFound("endpoint", id)
	}
	return e, err
}

func checkEndpointURL(raw string) error {
	u, err := url.Parse(raw)
	if err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.Host == "" {
		return invalid("url", "an http(s) URL")
	}
	if u.User != nil {
		return invalid("url", "credentials do not belong in the URL; the request is signed (docs/signing.md)")
	}
	if len(raw) > 2048 {
		return invalid("url", "at most 2048 characters")
	}
	return nil
}

func (s *Server) listEndpoints(w http.ResponseWriter, r *http.Request) (int, any, error) {
	limit, c, err := pageParams(r)
	if err != nil {
		return 0, nil, err
	}
	eps, err := store.ListEndpoints(r.Context(), s.Pool, callerFrom(r.Context()).Tenant, c.After, limit)
	if err != nil {
		return 0, nil, err
	}
	out := page[Endpoint]{Items: []Endpoint{}}
	for _, e := range eps {
		out.Items = append(out.Items, endpointJSON(e))
	}
	if len(eps) == limit {
		out.NextCursor = cursor{After: eps[len(eps)-1].ID}.encode()
	}
	return http.StatusOK, out, nil
}

type createEndpointBody struct {
	URL         string `json:"url"`
	Description string `json:"description"`
	RetryTier   string `json:"retry_tier"`
}

func (s *Server) createEndpoint(w http.ResponseWriter, r *http.Request) (int, any, error) {
	var in createEndpointBody
	if err := decode(r, &in); err != nil {
		return 0, nil, err
	}
	if err := checkEndpointURL(in.URL); err != nil {
		return 0, nil, err
	}
	if len(in.Description) > 500 {
		return 0, nil, invalid("description", "at most 500 characters")
	}
	if in.RetryTier == "" {
		in.RetryTier = "standard"
	}
	ctx := r.Context()
	var ep store.Endpoint
	secret := store.NewSecret()
	err := store.InTx(ctx, s.Pool, func(tx *store.Tx) error {
		var exists bool
		if err := tx.QueryRow(ctx, `SELECT EXISTS (SELECT 1 FROM retry_tiers WHERE name = $1)`, in.RetryTier).
			Scan(&exists); err != nil {
			return err
		}
		if !exists {
			return invalid("retry_tier", "no retry tier %q", in.RetryTier)
		}
		var err error
		ep, err = store.CreateEndpoint(ctx, tx, store.Endpoint{ID: "ep_" + strings.ReplaceAll(uuid.NewString(), "-", "")[:24],
			TenantID: callerFrom(ctx).Tenant, URL: in.URL, RetryTier: in.RetryTier, Description: in.Description}, secret)
		return err
	})
	if err != nil {
		return 0, nil, err
	}
	// The secret is in this answer only (ADR 0008): the dashboard shows it once.
	return http.StatusCreated, struct {
		Endpoint Endpoint `json:"endpoint"`
		Secret   string   `json:"secret"`
	}{endpointJSON(ep), secret}, nil
}

func (s *Server) getEndpoint(w http.ResponseWriter, r *http.Request) (int, any, error) {
	e, err := ownEndpoint(r.Context(), s.Pool, r.PathValue("id"))
	if err != nil {
		return 0, nil, err
	}
	return http.StatusOK, endpointJSON(e), nil
}

// updateEndpointBody has a pointer per field: a field left out is not changed.
type updateEndpointBody struct {
	URL         *string `json:"url"`
	Description *string `json:"description"`
	Disabled    *bool   `json:"disabled"`
}

func (s *Server) updateEndpoint(w http.ResponseWriter, r *http.Request) (int, any, error) {
	var in updateEndpointBody
	if err := decode(r, &in); err != nil {
		return 0, nil, err
	}
	ctx := r.Context()
	var out store.Endpoint
	err := store.InTx(ctx, s.Pool, func(tx *store.Tx) error {
		cur, err := ownEndpoint(ctx, tx, r.PathValue("id"))
		if err != nil {
			return err
		}
		next, columns := cur, []string{}
		if in.URL != nil {
			if err := checkEndpointURL(*in.URL); err != nil {
				return err
			}
			next.URL, columns = *in.URL, append(columns, "url")
		}
		if in.Description != nil {
			if len(*in.Description) > 500 {
				return invalid("description", "at most 500 characters")
			}
			next.Description, columns = *in.Description, append(columns, "description")
		}
		if in.Disabled != nil {
			next.Disabled, columns = *in.Disabled, append(columns, "disabled")
		}
		if len(columns) == 0 {
			out = cur
			return nil
		}
		out, err = store.UpdateEndpoint(ctx, tx, next, columns)
		return err
	})
	if err != nil {
		return 0, nil, err
	}
	return http.StatusOK, endpointJSON(out), nil
}

// Breaker is an endpoint's breaker as the portal shows it.
type Breaker struct {
	State            string     `json:"state"`
	Failures         int        `json:"failures"`
	ConsecutiveOpens int        `json:"consecutive_opens"`
	OpenedAt         *time.Time `json:"opened_at,omitempty"`
	ReopenAt         *time.Time `json:"next_try_at,omitempty"`
	Held             int64      `json:"held_deliveries"`
	// ByState counts the endpoint's deliveries per state.
	ByState map[string]int64 `json:"deliveries_by_state"`
}

func (s *Server) endpointBreaker(w http.ResponseWriter, r *http.Request) (int, any, error) {
	ctx := r.Context()
	e, err := ownEndpoint(ctx, s.Pool, r.PathValue("id"))
	if err != nil {
		return 0, nil, err
	}
	b, err := breaker.Get(ctx, s.Pool, e.ID)
	if err != nil {
		return 0, nil, err
	}
	out := Breaker{State: b.State, Failures: b.Failures, ConsecutiveOpens: b.ConsecutiveOpens, OpenedAt: b.OpenedAt,
		ReopenAt: b.ReopenAt}
	// How many of the endpoint's deliveries are in each state; held ones wait for the breaker.
	rows, err := s.Pool.Query(ctx, `SELECT state::text, count(*) FROM deliveries WHERE endpoint_id = $1 GROUP BY state`, e.ID)
	if err != nil {
		return 0, nil, err
	}
	defer rows.Close()
	out.ByState = map[string]int64{}
	for rows.Next() {
		var state string
		var n int64
		if err := rows.Scan(&state, &n); err != nil {
			return 0, nil, err
		}
		out.ByState[state] = n
	}
	out.Held = out.ByState["held"]
	return http.StatusOK, out, rows.Err()
}

// Test sends: at most testsPerMinute per endpoint (platform time), to keep the button from being a
// load generator against someone else's server.
const testsPerMinute = 10

// TestEventType is the type of a test request unless the tenant picks one of its own.
const TestEventType = "relay.test"

// TestSend is one test request and what came back.
type TestSend struct {
	ID         int64     `json:"id"`
	EventType  string    `json:"event_type"`
	Outcome    string    `json:"outcome"`
	StatusCode int       `json:"status_code,omitempty"`
	DurationMS int64     `json:"duration_ms"`
	Error      string    `json:"error,omitempty"`
	SentAt     time.Time `json:"sent_at"`
}

type testBody struct {
	EventType string          `json:"event_type"`
	Data      json.RawMessage `json:"data"`
}

func (s *Server) sendTest(w http.ResponseWriter, r *http.Request) (int, any, error) {
	var in testBody
	if r.ContentLength != 0 {
		if err := decode(r, &in); err != nil {
			return 0, nil, err
		}
	}
	if in.EventType == "" {
		in.EventType = TestEventType
	}
	if !validEventType(in.EventType) {
		return 0, nil, invalid("event_type", "lower-case, dot-separated words")
	}
	data := in.Data
	if len(data) == 0 {
		data = json.RawMessage(`{"message": "This is a test request from the relaybox portal."}`)
	}
	if !json.Valid(data) || len(data) > 16<<10 {
		return 0, nil, invalid("data", "a JSON value of at most 16 KiB")
	}
	ctx := r.Context()
	e, err := ownEndpoint(ctx, s.Pool, r.PathValue("id"))
	if err != nil {
		return 0, nil, err
	}
	if e.Disabled {
		return 0, nil, conflict("endpoint %s is disabled; enable it to send a test", e.ID)
	}
	now := clock.Now()
	var recent int
	if err := s.Pool.QueryRow(ctx, `SELECT count(*) FROM portal_test_sends WHERE endpoint_id = $1 AND sent_at > $2`,
		e.ID, now.Add(-time.Minute)).Scan(&recent); err != nil {
		return 0, nil, err
	}
	if recent >= testsPerMinute {
		w.Header().Set("Retry-After", "60")
		return 0, nil, &Problem{Status: http.StatusTooManyRequests, Title: "rate limited",
			Detail: fmt.Sprintf("at most %d test requests a minute per endpoint", testsPerMinute)}
	}
	cfg, err := worker.LoadEndpoint(ctx, s.Pool, e.ID)
	if err != nil {
		return 0, nil, err
	}
	id := "test_" + strings.ReplaceAll(uuid.NewString(), "-", "")[:20]
	body, _ := json.Marshal(map[string]any{"type": in.EventType, "test": true, "sent_at": now, "data": data})
	res := s.Sender.Send(ctx, delivery.Request{DeliveryID: id, EventID: id, EventType: in.EventType, Attempt: 1,
		URL: cfg.URL, Secret: cfg.Secret, Body: body})
	out := delivery.Classify(res)
	ts := TestSend{EventType: in.EventType, Outcome: string(out.Class), StatusCode: out.Status,
		DurationMS: res.Duration.Milliseconds(), Error: out.Err, SentAt: now}
	var status any
	if out.Status != 0 {
		status = out.Status
	}
	if err := s.Pool.QueryRow(ctx, `INSERT INTO portal_test_sends (tenant_id, endpoint_id, event_type, outcome, status_code,
			duration_ms, error, key_id, sent_at)
		VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) RETURNING id`, e.TenantID, e.ID, ts.EventType, ts.Outcome, status,
		ts.DurationMS, ts.Error, callerFrom(ctx).Key.ID, now).Scan(&ts.ID); err != nil {
		return 0, nil, err
	}
	return http.StatusOK, ts, nil
}

func (s *Server) listTests(w http.ResponseWriter, r *http.Request) (int, any, error) {
	ctx := r.Context()
	e, err := ownEndpoint(ctx, s.Pool, r.PathValue("id"))
	if err != nil {
		return 0, nil, err
	}
	rows, err := s.Pool.Query(ctx, `SELECT id, event_type, outcome, COALESCE(status_code, 0), duration_ms, error, sent_at
		FROM portal_test_sends WHERE endpoint_id = $1 ORDER BY id DESC LIMIT 20`, e.ID)
	if err != nil {
		return 0, nil, err
	}
	defer rows.Close()
	out := page[TestSend]{Items: []TestSend{}}
	for rows.Next() {
		var t TestSend
		if err := rows.Scan(&t.ID, &t.EventType, &t.Outcome, &t.StatusCode, &t.DurationMS, &t.Error, &t.SentAt); err != nil {
			return 0, nil, err
		}
		out.Items = append(out.Items, t)
	}
	return http.StatusOK, out, rows.Err()
}
