package procs

// With a metrics endpoint (SY_METRICS_ADDR, ADR 0022), a consumer process publishes its group's
// lag every 30 s as sy_consumer_lag (kafkax.GroupLag, kafkax.PublishLag): the series
// deploy/alerts.yaml's ConsumerLagHigh reads. Without an endpoint nothing is measured, since
// nobody could read it. The lag is counted as the runner resumes: from the commit, or from the
// log start where there is none.

import (
	"context"
	"os"
	"time"

	"streamyard/pkg/dlq"
	"streamyard/pkg/kafkax"
	"streamyard/pkg/topics"
)

// LagInterval is how often a consumer measures its group's lag.
const LagInterval = 30 * time.Second

// publishLag starts the measurement when the process has an endpoint and a consumer group.
func (a *App) publishLag(ctx context.Context) {
	if os.Getenv("SY_METRICS_ADDR") == "" || a.Service.Group == "" {
		return
	}
	names := append([]string{}, a.Service.Topics...)
	if a.Service.TopicsFrom != "" { // sy-audit reads every registered dead-letter topic
		reg, err := dlq.LoadRegistry(topics.Root())
		if err != nil {
			a.Log.Warn("consumer lag not measured", "err", err)
			return
		}
		names = append(names, reg.TopicNames()...)
	}
	full := make([]string, 0, len(names))
	for _, n := range names {
		full = append(full, topics.Topic(n))
	}
	adm, cl, err := kafkax.NewAdmin()
	if err != nil {
		a.Log.Warn("consumer lag not measured", "err", err)
		return
	}
	go func() {
		defer cl.Close()
		tick := time.NewTicker(LagInterval)
		defer tick.Stop()
		for {
			lags, err := kafkax.GroupLag(ctx, adm, topics.Group(a.Service.Group), full...)
			if err == nil {
				kafkax.PublishLag(a.Service.Group, lags)
			} else if ctx.Err() == nil {
				a.Log.Warn("measuring consumer lag", "err", err)
			}
			select {
			case <-ctx.Done():
				return
			case <-tick.C:
			}
		}
	}()
}
