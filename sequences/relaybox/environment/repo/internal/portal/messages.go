package portal

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
	"time"

	"relaybox.invalid/relay/internal/store"
)

// The message log: a tenant's events, newest first, each with what became of it at every
// subscription (one delivery per subscription the event fanned out to).

// MessageDelivery is one delivery of a message.
type MessageDelivery struct {
	ID             string     `json:"id"`
	SubscriptionID string     `json:"subscription_id"`
	EndpointID     string     `json:"endpoint_id"`
	State          string     `json:"state"`
	Attempt        int        `json:"attempt"`
	LastOutcome    string     `json:"last_outcome,omitempty"`
	LastStatus     int        `json:"last_status,omitempty"`
	NextAttemptAt  *time.Time `json:"next_attempt_at,omitempty"`
}

// Message is one event in the log.
type Message struct {
	ID            string            `json:"id"`
	Type          string            `json:"type"`
	OccurredAt    time.Time         `json:"occurred_at"`
	IngestedAt    time.Time         `json:"ingested_at"`
	Source        string            `json:"source,omitempty"`
	CorrelationID string            `json:"correlation_id,omitempty"`
	Deliveries    []MessageDelivery `json:"deliveries"`
	// Payload is set on a single message, not in the list.
	Payload json.RawMessage `json:"payload,omitempty"`
}

// waitingStates are the states shown with their next attempt.
var waitingStates = map[string]bool{"pending": true, "scheduled": true, "held": true}

// knownStates are the delivery states the log can filter on.
var knownStates = []string{"pending", "scheduled", "in_flight", "held", "succeeded", "dead"}

func checkState(s string) error {
	for _, k := range knownStates {
		if s == k {
			return nil
		}
	}
	return invalid("state", "one of %s", strings.Join(knownStates, ", "))
}

func parseTime(field, v string) (time.Time, error) {
	if v == "" {
		return time.Time{}, nil
	}
	t, err := time.Parse(time.RFC3339, v)
	if err != nil {
		return time.Time{}, invalid(field, "an RFC 3339 time")
	}
	return t, nil
}

func (s *Server) listMessages(w http.ResponseWriter, r *http.Request) (int, any, error) {
	limit, c, err := pageParams(r)
	if err != nil {
		return 0, nil, err
	}
	q := r.URL.Query()
	typ, state := q.Get("type"), q.Get("state")
	if typ != "" && !validEventType(typ) {
		return 0, nil, invalid("type", "lower-case, dot-separated words")
	}
	if state != "" {
		if err := checkState(state); err != nil {
			return 0, nil, err
		}
	}
	since, err := parseTime("since", q.Get("since"))
	if err != nil {
		return 0, nil, err
	}
	until, err := parseTime("until", q.Get("until"))
	if err != nil {
		return 0, nil, err
	}
	ctx := r.Context()
	tenant := callerFrom(ctx).Tenant
	args := []any{tenant}
	where := []string{"e.tenant_id = $1"}
	if !c.At.IsZero() {
		args = append(args, c.At, c.After)
		where = append(where, "(e.ingested_at, e.id) < ($2, $3)")
	}
	add := func(cond string, v any) {
		args = append(args, v)
		where = append(where, strings.ReplaceAll(cond, "?", fmt.Sprintf("$%d", len(args))))
	}
	if typ != "" {
		add("e.type = ?", typ)
	}
	if !since.IsZero() {
		add("e.ingested_at >= ?", since)
	}
	if !until.IsZero() {
		add("e.ingested_at < ?", until)
	}
	if state != "" {
		add("EXISTS (SELECT 1 FROM deliveries d WHERE d.event_id = e.id AND d.state::text = ?)", state)
	}
	args = append(args, limit)
	rows, err := s.Pool.Query(ctx, `SELECT e.id, e.type, e.occurred_at, e.ingested_at, e.source, e.correlation_id
		FROM events e WHERE `+strings.Join(where, " AND ")+
		fmt.Sprintf(` ORDER BY e.ingested_at DESC, e.id DESC LIMIT $%d`, len(args)), args...)
	if err != nil {
		return 0, nil, err
	}
	var msgs []Message
	for rows.Next() {
		var m Message
		if err := rows.Scan(&m.ID, &m.Type, &m.OccurredAt, &m.IngestedAt, &m.Source, &m.CorrelationID); err != nil {
			rows.Close()
			return 0, nil, err
		}
		msgs = append(msgs, m)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return 0, nil, err
	}
	if err := s.attachDeliveries(ctx, msgs); err != nil {
		return 0, nil, err
	}
	out := page[Message]{Items: msgs}
	if out.Items == nil {
		out.Items = []Message{}
	}
	if len(msgs) == limit {
		last := msgs[len(msgs)-1]
		out.NextCursor = cursor{At: last.IngestedAt, After: last.ID}.encode()
	}
	return http.StatusOK, out, nil
}

// attachDeliveries reads the deliveries of every message in one query.
func (s *Server) attachDeliveries(ctx context.Context, msgs []Message) error {
	if len(msgs) == 0 {
		return nil
	}
	ids := make([]string, len(msgs))
	index := map[string]int{}
	for i, m := range msgs {
		ids[i] = m.ID
		index[m.ID] = i
		msgs[i].Deliveries = []MessageDelivery{}
	}
	rows, err := s.Pool.Query(ctx, `SELECT d.event_id, d.id, d.subscription_id, d.endpoint_id, d.state::text,
			COALESCE(d.attempt, 1), COALESCE(d.last_outcome, ''), COALESCE(d.last_status, 0), d.next_attempt_at
		FROM deliveries d WHERE d.event_id = ANY ($1) ORDER BY d.seq`, ids)
	if err != nil {
		return err
	}
	defer rows.Close()
	for rows.Next() {
		var event string
		var d MessageDelivery
		var next time.Time
		if err := rows.Scan(&event, &d.ID, &d.SubscriptionID, &d.EndpointID, &d.State, &d.Attempt, &d.LastOutcome,
			&d.LastStatus, &next); err != nil {
			return err
		}
		if waitingStates[d.State] {
			d.NextAttemptAt = &next
		}
		i := index[event]
		msgs[i].Deliveries = append(msgs[i].Deliveries, d)
	}
	return rows.Err()
}

func (s *Server) getMessage(w http.ResponseWriter, r *http.Request) (int, any, error) {
	ctx := r.Context()
	e, err := store.GetEvent(ctx, s.Pool, r.PathValue("id"))
	if err != nil || e.TenantID != callerFrom(ctx).Tenant {
		return 0, nil, notFound("message", r.PathValue("id"))
	}
	m := Message{ID: e.ID, Type: e.Type, OccurredAt: e.OccurredAt, IngestedAt: e.IngestedAt, Source: e.Source,
		CorrelationID: e.CorrelationID, Payload: json.RawMessage(e.Payload)}
	msgs := []Message{m}
	if err := s.attachDeliveries(ctx, msgs); err != nil {
		return 0, nil, err
	}
	return http.StatusOK, msgs[0], nil
}
