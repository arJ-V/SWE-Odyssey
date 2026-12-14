// Package bridge is relay-bridge, the v0 HTTP ingest API (127.0.0.1:8088), kept for callers that
// have not moved to the gRPC Events service (docs/architecture.md, "Legacy ingest").
//
//	POST /v0/events         one v0 envelope            -> {"id": "<event id>"}
//	POST /v0/events:batch   {"events": [envelope...]}  -> {"ids": [...]}, in request order
//
// The caller's key is in X-Relay-Key and needs the scope bridge:ingest. A request with an
// Idempotency-Key that was seen before gets the same answer again (bridge_dedupe). The bridge
// writes the events with legacy_source = 'bridge' and publishes their ids on stream LEGACY; the
// dispatcher's legacy consumer makes their deliveries. These events have no outbox row.
package bridge

import (
	"context"
	"encoding/json"
	"errors"
	"log"
	"net/http"
	"regexp"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/nats-io/nats.go/jetstream"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/natsx"
)

// Envelope is a v0 event.
type Envelope struct {
	Event      string          `json:"event"`       // the event type
	Data       json.RawMessage `json:"data"`        // its body
	OccurredAt string          `json:"occurred_at"` // RFC 3339; default: now
	Source     string          `json:"source"`
}

// Bridge serves the v0 API.
type Bridge struct {
	Pool *pgxpool.Pool
	JS   jetstream.JetStream
}

var v0Type = regexp.MustCompile(`^[a-z0-9_]+(\.[a-z0-9_]+)*$`)

// Handler is the bridge's HTTP handler.
func (b *Bridge) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("POST /v0/events", func(w http.ResponseWriter, r *http.Request) {
		var env Envelope
		if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<20)).Decode(&env); err != nil {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid JSON"})
			return
		}
		b.ingest(w, r, []Envelope{env}, false)
	})
	mux.HandleFunc("POST /v0/events:batch", func(w http.ResponseWriter, r *http.Request) {
		var batch struct {
			Events []Envelope `json:"events"`
		}
		if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 8<<20)).Decode(&batch); err != nil {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid JSON"})
			return
		}
		b.ingest(w, r, batch.Events, true)
	})
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
	})
	return mux
}

func (b *Bridge) ingest(w http.ResponseWriter, r *http.Request, envs []Envelope, batch bool) {
	ctx := r.Context()
	key, err := store.KeyBySecret(ctx, b.Pool, r.Header.Get("X-Relay-Key"))
	if err != nil || !key.HasScope("bridge:ingest") || key.TenantID == "" {
		writeJSON(w, http.StatusUnauthorized, map[string]string{"error": "a tenant key with bridge:ingest is required"})
		return
	}
	if len(envs) == 0 || len(envs) > 100 {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "1 to 100 events"})
		return
	}
	for i, env := range envs {
		if !v0Type.MatchString(env.Event) {
			writeJSON(w, http.StatusBadRequest, map[string]any{"error": "bad event type", "index": i})
			return
		}
	}
	ids, err := b.writeEvents(ctx, key, r.Header.Get("Idempotency-Key"), envs)
	if err != nil {
		log.Printf("bridge: %v", err)
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "internal"})
		return
	}
	if batch {
		writeJSON(w, http.StatusOK, map[string][]string{"ids": ids})
	} else {
		writeJSON(w, http.StatusOK, map[string]string{"id": ids[0]})
	}
}

// writeEvents stores the events (or finds the ids stored for this Idempotency-Key) and
// publishes the new ones on LEGACY.
func (b *Bridge) writeEvents(ctx context.Context, key store.APIKey, dedupe string, envs []Envelope) ([]string, error) {
	var ids []string
	fresh := false
	tx, err := b.Pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx) //nolint:errcheck
	if dedupe != "" {
		if _, err := tx.Exec(ctx, `SELECT pg_advisory_xact_lock(hashtextextended($1, 1))`, dedupe); err != nil {
			return nil, err
		}
		err := tx.QueryRow(ctx, `SELECT event_ids FROM bridge_dedupe WHERE idempotency_key = $1`, dedupe).Scan(&ids)
		if err != nil && !errors.Is(err, pgx.ErrNoRows) {
			return nil, err
		}
	}
	if ids == nil {
		fresh = true
		now := clock.Now()
		for _, env := range envs {
			occurred := now
			if t, err := time.Parse(time.RFC3339Nano, env.OccurredAt); err == nil {
				occurred = t
			}
			data := []byte(env.Data)
			if len(strings.TrimSpace(string(data))) == 0 {
				data = []byte("{}")
			}
			id := "evt_" + strings.ReplaceAll(uuid.NewString(), "-", "")[:24]
			if _, err := tx.Exec(ctx, `INSERT INTO events (id, tenant_id, type, payload, occurred_at, ingested_at, source,
					legacy_source)
				VALUES ($1, $2, $3, $4, $5, $6, $7, 'bridge')`, id, key.TenantID, env.Event, data, occurred, now,
				env.Source); err != nil {
				return nil, err
			}
			ids = append(ids, id)
		}
		if dedupe != "" {
			if _, err := tx.Exec(ctx, `INSERT INTO bridge_dedupe (idempotency_key, key_id, event_ids, created_at)
				VALUES ($1, $2, $3, $4)`, dedupe, key.ID, ids, now); err != nil {
				return nil, err
			}
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, err
	}
	if fresh {
		for _, id := range ids {
			if _, err := b.JS.Publish(ctx, natsx.LegacySubject, []byte(id)); err != nil {
				return nil, err
			}
		}
	}
	return ids, nil
}

func writeJSON(w http.ResponseWriter, status int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(body)
}
