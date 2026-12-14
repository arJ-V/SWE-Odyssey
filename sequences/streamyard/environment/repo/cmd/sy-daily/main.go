// sy-daily keeps store_daily_totals (group store-daily, deploy/services.yaml).
package main

import (
	"context"

	"streamyard/internal/daily"
	"streamyard/internal/procs"
	"streamyard/pkg/codec"
	"streamyard/pkg/consume"
)

func main() {
	procs.Main("sy-daily", func(ctx context.Context, app *procs.App) error {
		if err := app.OpenPool(ctx, 4); err != nil {
			return err
		}
		if err := app.OpenRegistry(); err != nil {
			return err
		}
		if err := app.LoadDirectory(ctx); err != nil {
			return err
		}
		dec, err := codec.NewOrderDecoder(app.Writers, app.Dir.Zone)
		if err != nil {
			return err
		}
		sink := &daily.Sink{Pool: app.Pool, Decoder: dec, Dir: app.Dir, Log: app.Log}
		return consume.Run(ctx, consume.Config{
			Service: app.Name, Group: app.Group(), Topics: app.Topics(), Log: app.Log,
		}, sink.Handle)
	})
}
