// Package console is the operator console's data (ADR 0011): plans, tenants' dispatch quotas,
// expedite lanes (ADR 0014) and per-endpoint breaker policies (ADR 0015). The Console API
// (internal/api/console.go) and `relayctl` call it; every write runs in a store transaction and
// records its change in the outbox (ADR 0001).
//
// What the console writes is live configuration: each system has its own, made by its operators,
// and a release never seeds it. An ops step that has to change it calls these functions from a
// `go` op.
package console

import (
	"errors"
	"regexp"

	"github.com/jackc/pgx/v5"

	"relaybox.invalid/relay/internal/store"
)

// ErrNotFound is returned for a tenant, plan or endpoint that does not exist.
var ErrNotFound = store.ErrNotFound

var planName = regexp.MustCompile(`^[a-z][a-z0-9_]{0,31}$`)

func notFound(err error) error {
	if errors.Is(err, pgx.ErrNoRows) {
		return ErrNotFound
	}
	return err
}
