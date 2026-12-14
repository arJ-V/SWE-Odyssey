package portal

import (
	"net/http"
	"sort"
	"strconv"
	"strings"
	"time"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/signing"
)

// The attempt viewer: one delivery, every attempt made of it, and the request each attempt made as
// the dashboard shows it. relaybox does not store requests; the viewer describes what the Sender
// sends (internal/delivery: the same headers for every kind of attempt). A header's value is shown
// only when it is one of relaybox's own descriptive headers (viewerShows); every other value is
// redacted, since a customer may keep a credential in it (ADR 0008), and the signature is shown
// without its digest.

// HeaderView is one request header as the viewer shows it.
type HeaderView struct {
	Name     string `json:"name"`
	Value    string `json:"value"`
	Redacted bool   `json:"redacted,omitempty"`
}

// RequestView is the request an attempt made.
type RequestView struct {
	Method  string       `json:"method"`
	URL     string       `json:"url"`
	Headers []HeaderView `json:"headers"`
}

// AttemptView is one attempt.
type AttemptView struct {
	Attempt    int         `json:"attempt"`
	Kind       string      `json:"kind"`
	StartedAt  time.Time   `json:"started_at"`
	Outcome    string      `json:"outcome"`
	StatusCode int         `json:"status_code,omitempty"`
	Error      string      `json:"error,omitempty"`
	DurationMS int         `json:"duration_ms"`
	Request    RequestView `json:"request"`
}

// DeliveryView is the viewer's page.
type DeliveryView struct {
	ID             string        `json:"id"`
	EventID        string        `json:"event_id"`
	EventType      string        `json:"event_type"`
	SubscriptionID string        `json:"subscription_id"`
	EndpointID     string        `json:"endpoint_id"`
	State          string        `json:"state"`
	Attempts       []AttemptView `json:"attempts"`
}

// viewerShows are the headers whose values the viewer shows: relaybox's own descriptive headers,
// which carry nothing a customer chose.
var viewerShows = map[string]bool{
	"content-type":                          true,
	"user-agent":                            true,
	strings.ToLower(signing.HeaderDelivery): true,
	"x-relay-event":                         true,
	"x-relay-event-type":                    true,
	"x-relay-attempt":                       true,
	"x-relay-replay":                        true,
}

// RedactHeaders returns headers as the viewer shows them, sorted by name: values of headers not in
// viewerShows are replaced, and the signature keeps its timestamp but not its digests.
func RedactHeaders(h http.Header) []HeaderView {
	out := make([]HeaderView, 0, len(h))
	for name, values := range h {
		value := strings.Join(values, ", ")
		lower := strings.ToLower(name)
		switch {
		case lower == strings.ToLower(signing.HeaderSignature):
			out = append(out, HeaderView{Name: name, Value: redactSignature(value), Redacted: true})
		case viewerShows[lower]:
			out = append(out, HeaderView{Name: name, Value: value})
		default:
			out = append(out, HeaderView{Name: name, Value: "[redacted]", Redacted: true})
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out
}

// redactSignature keeps "t=<timestamp>" and replaces every digest.
func redactSignature(v string) string {
	parts := strings.Split(v, ",")
	for i, p := range parts {
		k, _, ok := strings.Cut(strings.TrimSpace(p), "=")
		if ok && k != "t" {
			parts[i] = k + "=[redacted]"
		}
	}
	return strings.Join(parts, ",")
}

// sentHeaders is the header set the Sender puts on an attempt (internal/delivery.Sender.Send),
// with the signature's digest left out: the viewer never had it.
func sentHeaders(deliveryID, eventID, eventType string, attempt int, replay bool, at time.Time) http.Header {
	h := http.Header{}
	h.Set("Content-Type", "application/json")
	h.Set("User-Agent", "relaybox-webhooks/1.0")
	h.Set(signing.HeaderDelivery, deliveryID)
	h.Set("X-Relay-Event", eventID)
	h.Set("X-Relay-Event-Type", eventType)
	h.Set("X-Relay-Attempt", strconv.Itoa(attempt))
	if replay {
		h.Set("X-Relay-Replay", "true")
	}
	h.Set(signing.HeaderSignature, "t="+strconv.FormatInt(at.Unix(), 10)+",v1=")
	return h
}

func (s *Server) getDelivery(w http.ResponseWriter, r *http.Request) (int, any, error) {
	ctx := r.Context()
	d, err := store.GetDelivery(ctx, s.Pool, r.PathValue("id"))
	if err != nil || d.TenantID != callerFrom(ctx).Tenant {
		return 0, nil, notFound("delivery", r.PathValue("id"))
	}
	e, err := store.GetEvent(ctx, s.Pool, d.EventID)
	if err != nil {
		return 0, nil, err
	}
	ep, err := store.GetEndpoint(ctx, s.Pool, d.EndpointID)
	if err != nil {
		return 0, nil, err
	}
	view := DeliveryView{ID: d.ID, EventID: d.EventID, EventType: e.Type, SubscriptionID: d.SubscriptionID,
		EndpointID: d.EndpointID, State: d.State, Attempts: []AttemptView{}}
	rows, err := s.Pool.Query(ctx, `SELECT attempt, kind, started_at, outcome, COALESCE(status_code, 0), error, duration_ms
		FROM delivery_attempts WHERE delivery_id = $1 ORDER BY id`, d.ID)
	if err != nil {
		return 0, nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var a AttemptView
		if err := rows.Scan(&a.Attempt, &a.Kind, &a.StartedAt, &a.Outcome, &a.StatusCode, &a.Error, &a.DurationMS); err != nil {
			return 0, nil, err
		}
		a.Request = RequestView{Method: http.MethodPost, URL: ep.URL,
			Headers: RedactHeaders(sentHeaders(d.ID, d.EventID, e.Type, a.Attempt, a.Kind == "replay", a.StartedAt))}
		view.Attempts = append(view.Attempts, a)
	}
	return http.StatusOK, view, rows.Err()
}
