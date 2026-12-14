// sy-ops runs a registered operation of internal/ops, as `go` ops steps do:
//
//	sy-ops <operation> [args...]
//	sy-ops list
package main

import (
	"context"
	"fmt"
	"os"

	"github.com/twmb/franz-go/pkg/kadm"

	"streamyard/internal/ops"
	"streamyard/internal/procs"
	"streamyard/pkg/kafkax"
	"streamyard/pkg/topics"
)

func main() {
	if len(os.Args) < 2 || os.Args[1] == "list" {
		for _, o := range ops.List() {
			fmt.Printf("%-28s %s\n", o[0], o[1])
		}
		if len(os.Args) < 2 {
			os.Exit(2)
		}
		return
	}
	name, args := os.Args[1], os.Args[2:]
	procs.Main("sy-ops", func(ctx context.Context, app *procs.App) error {
		if err := app.OpenPool(ctx, 4); err != nil {
			return err
		}
		if err := app.OpenRegistry(); err != nil {
			return err
		}
		if err := app.LoadDirectory(ctx); err != nil {
			return err
		}
		cl, err := kafkax.NewClient(kafkax.ProducerOptions()...)
		if err != nil {
			return err
		}
		defer cl.Close()
		env := &ops.Env{Root: topics.Root(), Out: os.Stdout, Log: app.Log, Pool: app.Pool, Client: cl,
			Admin: kadm.NewClient(cl), Registry: app.Registry, Writers: app.Writers, Dir: app.Dir,
			Step: os.Getenv("SY_OPS_STEP")}
		return ops.Run(ctx, env, name, args)
	})
}
