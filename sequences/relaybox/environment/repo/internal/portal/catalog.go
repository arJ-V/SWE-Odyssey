package portal

import (
	"fmt"
	"net/http"
	"time"

	"relaybox.invalid/relay/pkg/clock"
)

// The event catalogue and an endpoint's deliveries: what the dashboard needs to show a tenant which
// event types it sends and what one endpoint received.

// EventType is one event type the tenant sent in the window.
type EventType struct {
	Type      string    `json:"type"`
	Events    int64     `json:"events"`
	LastSeen  time.Time `json:"last_seen"`
	FirstSeen time.Time `json:"first_seen"`
}

// catalogDays is the window of the catalogue.
const catalogDays = 30

func (s *Server) eventTypes(w http.ResponseWriter, r *http.Request) (int, any, error) {
	ctx := r.Context()
	since := clock.Now().AddDate(0, 0, -catalogDays)
	rows, err := s.Pool.Query(ctx, `SELECT type, count(*), max(ingested_at), min(ingested_at) FROM events
		WHERE tenant_id = $1 AND ingested_at >= $2 GROUP BY type ORDER BY count(*) DESC, type LIMIT 500`,
		callerFrom(ctx).Tenant, since)
	if err != nil {
		return 0, nil, err
	}
	defer rows.Close()
	out := page[EventType]{Items: []EventType{}}
	for rows.Next() {
		var e EventType
		if err := rows.Scan(&e.Type, &e.Events, &e.LastSeen, &e.FirstSeen); err != nil {
			return 0, nil, err
		}
		out.Items = append(out.Items, e)
	}
	return http.StatusOK, out, rows.Err()
}

// EndpointDelivery is one delivery to an endpoint.
type EndpointDelivery struct {
	ID          string    `json:"id"`
	EventID     string    `json:"event_id"`
	EventType   string    `json:"event_type"`
	State       string    `json:"state"`
	Attempt     int       `json:"attempt"`
	LastOutcome string    `json:"last_outcome,omitempty"`
	LastStatus  int       `json:"last_status,omitempty"`
	CreatedAt   time.Time `json:"created_at"`
	Seq         int64     `json:"-"`
}

func (s *Server) endpointDeliveries(w http.ResponseWriter, r *http.Request) (int, any, error) {
	ctx := r.Context()
	e, err := ownEndpoint(ctx, s.Pool, r.PathValue("id"))
	if err != nil {
		return 0, nil, err
	}
	limit, c, err := pageParams(r)
	if err != nil {
		return 0, nil, err
	}
	state := r.URL.Query().Get("state")
	if state != "" {
		if err := checkState(state); err != nil {
			return 0, nil, err
		}
	}
	var after int64
	if c.After != "" {
		if _, err := fmt.Sscan(c.After, &after); err != nil {
			return 0, nil, invalid("cursor", "not a cursor this API returned")
		}
	}
	// Newest first: by seq, descending; the cursor is the last seq shown.
	rows, err := s.Pool.Query(ctx, `SELECT d.id, d.event_id, e.type, d.state::text, COALESCE(d.attempt, 1),
			COALESCE(d.last_outcome, ''), COALESCE(d.last_status, 0), d.created_at, d.seq
		FROM deliveries d JOIN events e ON e.id = d.event_id
		WHERE d.endpoint_id = $1 AND ($2 = '' OR d.state::text = $2) AND ($3 = 0 OR d.seq < $3)
		ORDER BY d.seq DESC LIMIT $4`, e.ID, state, after, limit)
	if err != nil {
		return 0, nil, err
	}
	defer rows.Close()
	out := page[EndpointDelivery]{Items: []EndpointDelivery{}}
	for rows.Next() {
		var d EndpointDelivery
		if err := rows.Scan(&d.ID, &d.EventID, &d.EventType, &d.State, &d.Attempt, &d.LastOutcome, &d.LastStatus,
			&d.CreatedAt, &d.Seq); err != nil {
			return 0, nil, err
		}
		out.Items = append(out.Items, d)
	}
	if err := rows.Err(); err != nil {
		return 0, nil, err
	}
	if len(out.Items) == limit {
		out.NextCursor = cursor{After: fmt.Sprint(out.Items[len(out.Items)-1].Seq)}.encode()
	}
	return http.StatusOK, out, nil
}
