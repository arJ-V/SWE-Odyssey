// sy-audit indexes every dead-letter topic of deploy/dlq.yaml into dead_letters (group
// audit-indexer).
package main

import (
	"context"

	"streamyard/internal/audit"
	"streamyard/internal/procs"
	"streamyard/pkg/consume"
	"streamyard/pkg/dlq"
	"streamyard/pkg/topics"
)

func main() {
	procs.Main("sy-audit", func(ctx context.Context, app *procs.App) error {
		if err := app.OpenPool(ctx, 4); err != nil {
			return err
		}
		reg, err := dlq.LoadRegistry(topics.Root())
		if err != nil {
			return err
		}
		ix := &audit.Indexer{Pool: app.Pool}
		return consume.Run(ctx, consume.Config{
			Service: app.Name, Group: app.Group(), Topics: reg.TopicNames(), Log: app.Log,
		}, ix.Handle)
	})
}
