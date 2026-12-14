package worker

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"time"

	"github.com/nats-io/nats.go/jetstream"

	"relaybox.invalid/relay/internal/breaker"
	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/internal/dispatch"
	"relaybox.invalid/relay/internal/retry"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// handle runs one job and acknowledges it; a job that could not be run is delivered again.
func (w *Worker) handle(ctx context.Context, msg jetstream.Msg) {
	var job dispatch.Job
	if err := json.Unmarshal(msg.Data(), &job); err != nil {
		log.Printf("%s: unreadable job: %v", w.instance, err)
		_ = msg.Term()
		return
	}
	jobCtx, cancel := context.WithTimeout(ctx, w.ackWait-time.Second)
	defer cancel()
	if err := w.deliver(jobCtx, job); err != nil {
		log.Printf("%s: delivery %s attempt %d: %v", w.instance, job.DeliveryID, job.Attempt, err)
		_ = msg.NakWithDelay(time.Second)
		return
	}
	_ = msg.Ack()
}

// deliver sends one attempt of a delivery and moves the delivery on:
//
//	ok                                        succeeded
//	a probe while the breaker did not close   held again (the breaker reopened)
//	a permanent refusal (4xx but 408, 429)    dead
//	the tier's last attempt                   dead
//	anything else                             scheduled, next attempt after the tier's delay
func (w *Worker) deliver(ctx context.Context, job dispatch.Job) error {
	d, err := store.GetDelivery(ctx, w.pool, job.DeliveryID)
	if errors.Is(err, store.ErrNotFound) {
		return nil
	}
	if err != nil {
		return err
	}
	if d.State != "in_flight" {
		return nil // finished by another job already
	}
	event, err := store.GetEvent(ctx, w.pool, d.EventID)
	if err != nil {
		return err
	}
	if _, err := w.cache.Subscription(ctx, d.SubscriptionID, job.Versions.Subscription); err != nil {
		return fmt.Errorf("subscription %s: %w", d.SubscriptionID, err)
	}
	endpoint, err := w.cache.Endpoint(ctx, d.EndpointID, job.Versions.Endpoint)
	if err != nil {
		return fmt.Errorf("endpoint %s: %w", d.EndpointID, err)
	}
	tier, err := w.tiers.Get(ctx, w.pool, endpoint.RetryTier)
	if err != nil {
		return err
	}
	started := clock.Now()
	res := w.sender.Send(ctx, delivery.Request{DeliveryID: d.ID, EventID: event.ID, EventType: event.Type,
		Attempt: job.Attempt, URL: endpoint.URL, Secret: endpoint.Secret, Body: event.Payload})
	out := delivery.Classify(res)
	return store.InTx(ctx, w.pool, func(tx *store.Tx) error {
		if err := store.RecordAttempt(ctx, tx, store.Attempt{DeliveryID: d.ID, Attempt: job.Attempt, Kind: job.Kind,
			StartedAt: started, Outcome: string(out.Class), Status: out.Status, Error: out.Err,
			Duration: res.Duration, Worker: w.instance}); err != nil {
			return err
		}
		tripOn, err := breaker.TripOnFor(ctx, tx, endpoint.ID)
		if err != nil {
			return err
		}
		state, err := breaker.Report(ctx, tx, endpoint.ID, out.CountsAgainst(tripOn), job.Kind == "probe")
		if err != nil {
			return err
		}
		next, to := clock.Now(), ""
		switch {
		case out.Class == delivery.OK:
			to = "succeeded"
		case job.Kind == "probe" && state != breaker.StateClosed:
			to = "held"
		case out.Permanent(), retry.Exhausted(tier, job.Attempt):
			to = "dead"
		default:
			to = "scheduled"
			next = next.Add(retry.Delay(tier, job.Attempt, retry.Jitter()))
		}
		_, err = store.FinishDelivery(ctx, tx, d.ID, to, next, string(out.Class), out.Status)
		return err
	})
}
