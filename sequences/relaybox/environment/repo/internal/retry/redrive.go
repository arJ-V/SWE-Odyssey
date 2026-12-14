package retry

import (
	"context"

	"relaybox.invalid/relay/internal/breaker"
)

// Due is a scheduled delivery whose next attempt has come due (the dispatcher's claim finds them,
// internal/dispatch/claim.go).
type Due struct {
	ID         string
	TenantID   string
	EndpointID string
}

// Hand is how deliveries reach the workers: the dispatcher's publisher.
type Hand interface {
	PublishDirect(ctx context.Context, deliveryIDs []string, kind string) error
}

// Redrive moves due retries on to their next attempt. A retry whose endpoint's breaker is not
// closed is left where it is, for the send loop to hold; the others are handed to the workers as
// kind "retry", which counts their next attempt and logs each dispatch.
func Redrive(ctx context.Context, q breaker.Execer, hand Hand, due []Due) error {
	open := map[string]bool{}
	var ids []string
	for _, r := range due {
		blocked, seen := open[r.EndpointID]
		if !seen {
			b, err := breaker.Get(ctx, q, r.EndpointID)
			blocked = err == nil && b.State != breaker.StateClosed
			open[r.EndpointID] = blocked
		}
		if !blocked {
			ids = append(ids, r.ID)
		}
	}
	return hand.PublishDirect(ctx, ids, "retry")
}
