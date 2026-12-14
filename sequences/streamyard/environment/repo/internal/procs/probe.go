package procs

// The three things every process connects to, checked once each with the process's own
// identity: the Kafka cluster, the schema registry and Postgres. A probe says whether the
// dependency answered, how long it took and what it said about itself, and never prints a secret.

import (
	"context"
	"fmt"
	"sync"
	"time"

	"streamyard/pkg/kafkax"
	"streamyard/pkg/pg"
	"streamyard/pkg/registry"
)

// Probe is the result of checking one dependency.
type Probe struct {
	Name   string // kafka, registry, postgres
	Detail string // what it said: brokers, subjects, database and server version
	Took   time.Duration
	Err    error
}

// OK reports whether the dependency answered.
func (p Probe) OK() bool { return p.Err == nil }

func timed(name string, fn func() (string, error)) Probe {
	t0 := time.Now()
	detail, err := fn()
	return Probe{Name: name, Detail: detail, Took: time.Since(t0), Err: err}
}

// ProbeKafka lists the brokers with the process's identity.
func ProbeKafka(ctx context.Context) Probe {
	return timed("kafka", func() (string, error) {
		id, err := kafkax.FromEnv()
		if err != nil {
			return "", err
		}
		adm, cl, err := kafkax.NewAdmin()
		if err != nil {
			return "", err
		}
		defer cl.Close()
		brokers, err := adm.ListBrokers(ctx)
		if err != nil {
			return "", err
		}
		return fmt.Sprintf("%d broker(s), user %s", len(brokers), orNone(id.User)), nil
	})
}

// ProbeRegistry lists the registry's subjects.
func ProbeRegistry(ctx context.Context) Probe {
	return timed("registry", func() (string, error) {
		reg, err := registry.FromEnv()
		if err != nil {
			return "", err
		}
		subjects, err := reg.Subjects(ctx)
		if err != nil {
			return "", err
		}
		return fmt.Sprintf("%d subject(s)", len(subjects)), nil
	})
}

// ProbePostgres opens a connection and asks for the database and the server version.
func ProbePostgres(ctx context.Context) Probe {
	return timed("postgres", func() (string, error) {
		pool, err := pg.Open(ctx, 1)
		if err != nil {
			return "", err
		}
		defer pool.Close()
		var db, user, version string
		if err := pool.QueryRow(ctx, `SELECT current_database(), current_user, current_setting('server_version')`).Scan(&db, &user, &version); err != nil {
			return "", err
		}
		return fmt.Sprintf("database %s, user %s, PostgreSQL %s", db, user, version), nil
	})
}

// Probes checks the three at once, each within timeout.
func Probes(ctx context.Context, timeout time.Duration) []Probe {
	fns := []func(context.Context) Probe{ProbeKafka, ProbeRegistry, ProbePostgres}
	out := make([]Probe, len(fns))
	var wg sync.WaitGroup
	for i, fn := range fns {
		wg.Add(1)
		go func() {
			defer wg.Done()
			pctx, cancel := context.WithTimeout(ctx, timeout)
			defer cancel()
			out[i] = fn(pctx)
		}()
	}
	wg.Wait()
	return out
}

func orNone(s string) string {
	if s == "" {
		return "(none)"
	}
	return s
}
