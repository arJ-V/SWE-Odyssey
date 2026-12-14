package portal

import (
	"net/http"
	"time"

	"relaybox.invalid/relay/internal/auditexport"
	"relaybox.invalid/relay/internal/console"
	"relaybox.invalid/relay/internal/metering"
	"relaybox.invalid/relay/pkg/clock"
)

// The tenant's own account pages: who it is, what it used, its keys (never their secrets) and its
// audit sinks. Changes to keys and sinks are made by relaybox's operators (keys) or through the
// AuditExport API (sinks); the portal shows them.

// Me is the account page.
type Me struct {
	Tenant        string            `json:"tenant"`
	Name          string            `json:"name"`
	Plan          string            `json:"plan"`
	Endpoints     int               `json:"endpoints"`
	Subscriptions int               `json:"subscriptions"`
	Contacts      map[string]string `json:"contacts"`
	KeyID         string            `json:"key_id"`
	Since         time.Time         `json:"customer_since"`
}

func (s *Server) me(w http.ResponseWriter, r *http.Request) (int, any, error) {
	ctx := r.Context()
	c := callerFrom(ctx)
	t, err := console.GetTenantDetail(ctx, s.Pool, c.Tenant)
	if err != nil {
		return 0, nil, err
	}
	contacts, err := console.ListContacts(ctx, s.Pool, c.Tenant)
	if err != nil {
		return 0, nil, err
	}
	out := Me{Tenant: t.ID, Name: t.Name, Plan: t.Plan, Endpoints: t.Endpoints, Subscriptions: t.Subscriptions,
		Contacts: map[string]string{}, KeyID: c.Key.ID, Since: t.CreatedAt}
	for _, ct := range contacts {
		out.Contacts[ct.Kind] = ct.Email
	}
	return http.StatusOK, out, nil
}

// UsageDay is one day of the tenant's usage.
type UsageDay struct {
	Day           string `json:"day"`
	Dispatches    int64  `json:"dispatches"`
	FirstAttempts int64  `json:"first_attempts"`
	Retries       int64  `json:"retries"`
	Replays       int64  `json:"replays"`
	PayloadBytes  int64  `json:"payload_bytes"`
	Final         bool   `json:"final"`
}

func (s *Server) usage(w http.ResponseWriter, r *http.Request) (int, any, error) {
	ctx := r.Context()
	from, to, err := metering.Range(r.URL.Query().Get("from"), r.URL.Query().Get("to"), clock.Now())
	if err != nil {
		return 0, nil, invalid("from", "%v", err)
	}
	days, err := metering.List(ctx, s.Pool, callerFrom(ctx).Tenant, from, to)
	if err != nil {
		return 0, nil, err
	}
	out := page[UsageDay]{Items: []UsageDay{}}
	for _, d := range days {
		out.Items = append(out.Items, UsageDay{Day: d.Day.Format("2006-01-02"), Dispatches: d.Total(),
			FirstAttempts: d.FirstAttempts, Retries: d.Retries, Replays: d.Replays, PayloadBytes: d.PayloadBytes,
			Final: d.Closed()})
	}
	return http.StatusOK, out, nil
}

// KeyView is one of the tenant's keys.
type KeyView struct {
	ID         string     `json:"id"`
	Name       string     `json:"name"`
	Scopes     []string   `json:"scopes"`
	CreatedAt  time.Time  `json:"created_at"`
	LastUsedAt *time.Time `json:"last_used_at,omitempty"`
}

func (s *Server) keys(w http.ResponseWriter, r *http.Request) (int, any, error) {
	ctx := r.Context()
	keys, err := console.ListKeys(ctx, s.Pool, console.KeyFilter{TenantID: callerFrom(ctx).Tenant})
	if err != nil {
		return 0, nil, err
	}
	out := page[KeyView]{Items: []KeyView{}}
	for _, k := range keys {
		out.Items = append(out.Items, KeyView{ID: k.ID, Name: k.Name, Scopes: k.Scopes, CreatedAt: k.CreatedAt,
			LastUsedAt: k.LastUsedAt})
	}
	return http.StatusOK, out, nil
}

// SinkView is one of the tenant's audit sinks.
type SinkView struct {
	ID        string     `json:"id"`
	URL       string     `json:"url"`
	Format    string     `json:"format"`
	Healthy   bool       `json:"healthy"`
	LastError string     `json:"last_error,omitempty"`
	LastAckAt *time.Time `json:"last_ack_at,omitempty"`
}

func (s *Server) auditSinks(w http.ResponseWriter, r *http.Request) (int, any, error) {
	ctx := r.Context()
	sinks, err := auditexport.List(ctx, s.Pool, callerFrom(ctx).Tenant, false)
	if err != nil {
		return 0, nil, err
	}
	out := page[SinkView]{Items: []SinkView{}}
	for _, sk := range sinks {
		out.Items = append(out.Items, SinkView{ID: sk.ID, URL: sk.URL, Format: sk.Format, Healthy: sk.Failures == 0,
			LastError: sk.LastError, LastAckAt: sk.LastAckAt})
	}
	return http.StatusOK, out, nil
}
