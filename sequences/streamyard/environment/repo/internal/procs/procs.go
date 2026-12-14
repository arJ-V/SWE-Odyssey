// Package procs is the common start of every streamyard process: logging, the signal context,
// metrics, and the clients a process asks for (Postgres, Kafka, the registry, the directory).
package procs

import (
	"context"
	"fmt"
	"log/slog"
	"os"
	"os/signal"
	"syscall"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/codec"
	"streamyard/pkg/dlq"
	"streamyard/pkg/kafkax"
	"streamyard/pkg/metrics"
	"streamyard/pkg/pg"
	"streamyard/pkg/registry"
	"streamyard/pkg/stores"
	"streamyard/pkg/topics"
)

// App is a running process.
type App struct {
	Name     string
	Log      *slog.Logger
	Service  topics.ServiceSpec
	Pool     *pgxpool.Pool
	Registry *registry.Client
	Writers  *codec.Writers
	Dir      *stores.Directory
	Producer *kgo.Client
}

// Main runs a process: fn gets a context cancelled on SIGTERM or SIGINT. A non-nil error exits 1.
func Main(name string, fn func(ctx context.Context, app *App) error) {
	log := slog.New(slog.NewJSONHandler(os.Stderr, nil)).With("service", name)
	if inst := os.Getenv("SY_INSTANCE"); inst != "" {
		log = log.With("instance", inst)
	}
	os.Setenv("SY_SERVICE", name)
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()
	metrics.Serve()
	app := &App{Name: name, Log: log}
	if svc, err := topics.Service(name); err == nil {
		app.Service = svc
	} else {
		log.Warn("no entry in deploy/services.yaml", "err", err)
	}
	app.publishLag(ctx)
	err := fn(ctx, app)
	app.close()
	if err != nil && ctx.Err() == nil {
		log.Error("exiting", "err", err)
		fmt.Fprintf(os.Stderr, "%s: %v\n", name, err)
		os.Exit(1)
	}
	log.Info("stopped")
}

func (a *App) close() {
	if a.Producer != nil {
		a.Producer.Close()
	}
	if a.Pool != nil {
		a.Pool.Close()
	}
}

// OpenPool opens the Postgres pool.
func (a *App) OpenPool(ctx context.Context, maxConns int32) error {
	p, err := pg.Open(ctx, maxConns)
	if err != nil {
		return err
	}
	a.Pool = p
	return nil
}

// OpenRegistry opens the registry client and the writer-schema cache.
func (a *App) OpenRegistry() error {
	r, err := registry.FromEnv()
	if err != nil {
		return err
	}
	a.Registry = r
	a.Writers = codec.NewWriters(r)
	return nil
}

// LoadDirectory loads the store and warehouse directory (needs the pool).
func (a *App) LoadDirectory(ctx context.Context) error {
	d, err := stores.Load(ctx, a.Pool)
	if err != nil {
		return err
	}
	a.Dir = d
	return nil
}

// DeadLetters returns the dead-letter writer of the service's group.
func (a *App) DeadLetters() (*dlq.Writer, error) {
	if a.Service.Group == "" {
		return nil, fmt.Errorf("%s has no consumer group in deploy/services.yaml", a.Name)
	}
	if a.Producer == nil {
		cl, err := kafkax.NewClient(kafkax.ProducerOptions()...)
		if err != nil {
			return nil, err
		}
		a.Producer = cl
	}
	return dlq.NewWriter(a.Producer, a.Service.Group, a.Name), nil
}

// Topics returns the service's topics as deploy/services.yaml lists them.
func (a *App) Topics() []string { return a.Service.Topics }

// Group returns the service's consumer group.
func (a *App) Group() string { return a.Service.Group }
