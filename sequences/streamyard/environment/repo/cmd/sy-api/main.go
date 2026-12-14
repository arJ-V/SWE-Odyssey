// sy-api serves the read API (internal/api) on SY_API_ADDR.
package main

import (
	"context"
	"errors"
	"net/http"
	"os"
	"time"

	"streamyard/internal/api"
	"streamyard/internal/procs"
)

func main() {
	procs.Main("sy-api", func(ctx context.Context, app *procs.App) error {
		if err := app.OpenPool(ctx, 16); err != nil {
			return err
		}
		if err := app.LoadDirectory(ctx); err != nil {
			return err
		}
		addr := os.Getenv("SY_API_ADDR")
		if addr == "" {
			addr = "127.0.0.1:8300"
		}
		srv := &http.Server{Addr: addr, Handler: api.New(app.Pool, app.Dir, app.Log), ReadHeaderTimeout: 10 * time.Second}
		go func() {
			<-ctx.Done()
			sctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			defer cancel()
			_ = srv.Shutdown(sctx)
		}()
		app.Log.Info("listening", "addr", addr)
		if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			return err
		}
		return nil
	})
}
