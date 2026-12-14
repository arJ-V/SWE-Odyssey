// sy-orders lands orders.v2 in the orders tables (group orders-sink, deploy/services.yaml).
package main

import (
	"context"

	"streamyard/internal/orders"
	"streamyard/internal/procs"
	"streamyard/pkg/codec"
	"streamyard/pkg/consume"
)

func main() {
	procs.Main("sy-orders", func(ctx context.Context, app *procs.App) error {
		if err := app.OpenPool(ctx, 8); err != nil {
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
		letters, err := app.DeadLetters()
		if err != nil {
			return err
		}
		sink := &orders.Sink{Pool: app.Pool, Decoder: dec, Dir: app.Dir}
		return consume.Run(ctx, consume.Config{
			Service: app.Name, Group: app.Group(), Topics: app.Topics(), DLQ: letters, Log: app.Log,
		}, sink.Handle)
	})
}
