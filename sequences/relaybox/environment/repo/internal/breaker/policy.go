package breaker

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
)

// Policy is an endpoint's breaker policy (ADR 0015), set through the console
// (internal/console): while it applies, TripOn replaces the machine's trip_on for that endpoint.
type Policy struct {
	EndpointID string
	TripOn     []string
	Until      time.Time
	Note       string
	SetBy      string
	SetAt      time.Time
}

// GetPolicy reads an endpoint's breaker policy; ok is false when it has none.
func GetPolicy(ctx context.Context, q Execer, endpointID string) (Policy, bool, error) {
	p := Policy{EndpointID: endpointID}
	err := q.QueryRow(ctx, `SELECT trip_on, until, note, set_by, set_at FROM breaker_policies WHERE endpoint_id = $1`,
		endpointID).Scan(&p.TripOn, &p.Until, &p.Note, &p.SetBy, &p.SetAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return Policy{}, false, nil
	}
	return p, err == nil, err
}

// TripOnFor is the set of outcome classes that count against an endpoint: its policy's, when it
// has one, otherwise the machine's (TripOn, from machine.yaml).
func TripOnFor(ctx context.Context, q Execer, endpointID string) (map[string]bool, error) {
	p, ok, err := GetPolicy(ctx, q, endpointID)
	if err != nil || !ok {
		return TripOn, err
	}
	set := make(map[string]bool, len(p.TripOn))
	for _, c := range p.TripOn {
		set[c] = true
	}
	return set, nil
}
