// sy-payments lands payments.v1 in the payments table (group payments-sink).
package main

import (
	"context"

	avropayments "streamyard/gen/avro/payments"
	"streamyard/internal/payments"
	"streamyard/internal/procs"
	"streamyard/pkg/codec"
	"streamyard/pkg/consume"
)

func main() {
	procs.Main("sy-payments", func(ctx context.Context, app *procs.App) error {
		if err := app.OpenPool(ctx, 4); err != nil {
			return err
		}
		if err := app.OpenRegistry(); err != nil {
			return err
		}
		reader, err := codec.NewReader[avropayments.Payment](avropayments.Schema, app.Writers)
		if err != nil {
			return err
		}
		currencies, err := payments.Currencies(ctx, app.Pool)
		if err != nil {
			return err
		}
		letters, err := app.DeadLetters()
		if err != nil {
			return err
		}
		sink := &payments.Sink{Pool: app.Pool, Reader: reader, Currencies: currencies}
		return consume.Run(ctx, consume.Config{
			Service: app.Name, Group: app.Group(), Topics: app.Topics(), DLQ: letters, Log: app.Log,
		}, sink.Handle)
	})
}
