package portal

import (
	"net/http"
	"sort"
	"time"

	"relaybox.invalid/relay/pkg/clock"
)

// An endpoint's health over the last day (platform time): how many attempts its receiver got, how many
// it accepted, how fast it answered, and the latest failure. The dashboard shows it on the endpoint's
// page, next to the breaker.

// Health is the health page of one endpoint.
type Health struct {
	Window      string           `json:"window"`
	Attempts    int64            `json:"attempts"`
	Accepted    int64            `json:"accepted"`
	SuccessRate float64          `json:"success_rate"`
	ByOutcome   map[string]int64 `json:"by_outcome"`
	P50MS       int              `json:"p50_ms"`
	P95MS       int              `json:"p95_ms"`
	LastFailure *Failure         `json:"last_failure,omitempty"`
}

// Failure is an attempt the receiver did not accept.
type Failure struct {
	At         time.Time `json:"at"`
	Outcome    string    `json:"outcome"`
	StatusCode int       `json:"status_code,omitempty"`
	Error      string    `json:"error,omitempty"`
	DeliveryID string    `json:"delivery_id"`
}

// healthSample is the most attempts the percentiles are computed over.
const healthSample = 5000

func percentile(sorted []int, p float64) int {
	if len(sorted) == 0 {
		return 0
	}
	return sorted[int(p*float64(len(sorted)-1))]
}

func (s *Server) endpointHealth(w http.ResponseWriter, r *http.Request) (int, any, error) {
	ctx := r.Context()
	e, err := ownEndpoint(ctx, s.Pool, r.PathValue("id"))
	if err != nil {
		return 0, nil, err
	}
	since := clock.Now().Add(-24 * time.Hour)
	out := Health{Window: "24h", ByOutcome: map[string]int64{}}
	rows, err := s.Pool.Query(ctx, `SELECT a.outcome, count(*) FROM delivery_attempts a JOIN deliveries d ON d.id = a.delivery_id
		WHERE d.endpoint_id = $1 AND a.started_at >= $2 GROUP BY a.outcome`, e.ID, since)
	if err != nil {
		return 0, nil, err
	}
	for rows.Next() {
		var outcome string
		var n int64
		if err := rows.Scan(&outcome, &n); err != nil {
			rows.Close()
			return 0, nil, err
		}
		out.ByOutcome[outcome] = n
		out.Attempts += n
		if outcome == "ok" {
			out.Accepted += n
		}
	}
	rows.Close()
	if out.Attempts > 0 {
		out.SuccessRate = float64(out.Accepted) / float64(out.Attempts)
	}
	rows, err = s.Pool.Query(ctx, `SELECT a.duration_ms FROM delivery_attempts a JOIN deliveries d ON d.id = a.delivery_id
		WHERE d.endpoint_id = $1 AND a.started_at >= $2 ORDER BY a.id DESC LIMIT $3`, e.ID, since, healthSample)
	if err != nil {
		return 0, nil, err
	}
	var durations []int
	for rows.Next() {
		var ms int
		if err := rows.Scan(&ms); err != nil {
			rows.Close()
			return 0, nil, err
		}
		durations = append(durations, ms)
	}
	rows.Close()
	sort.Ints(durations)
	out.P50MS, out.P95MS = percentile(durations, 0.5), percentile(durations, 0.95)
	var f Failure
	err = s.Pool.QueryRow(ctx, `SELECT a.started_at, a.outcome, COALESCE(a.status_code, 0), a.error, a.delivery_id
		FROM delivery_attempts a JOIN deliveries d ON d.id = a.delivery_id
		WHERE d.endpoint_id = $1 AND a.started_at >= $2 AND a.outcome <> 'ok' ORDER BY a.id DESC LIMIT 1`, e.ID, since).
		Scan(&f.At, &f.Outcome, &f.StatusCode, &f.Error, &f.DeliveryID)
	if err == nil {
		out.LastFailure = &f
	}
	return http.StatusOK, out, nil
}
