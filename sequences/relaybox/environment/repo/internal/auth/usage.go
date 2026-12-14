package auth

import (
	"context"
	"log"
	"sync"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"google.golang.org/grpc"

	"relaybox.invalid/relay/pkg/clock"
)

// Key usage: when each key last authenticated, for the console's key list and the quarterly key
// review (docs/runbooks/key-review.md). It is bookkeeping (api_key_usage is an internal table), so
// it is written outside the call's transaction, at most once per key per usageEvery, by one
// background writer; a busy key costs one row write a minute, and a lost update only makes
// "last used" a minute older.

const usageEvery = time.Minute

// UsageRecorder records the last use of each key.
type UsageRecorder struct {
	pool  *pgxpool.Pool
	now   func() time.Time
	mu    sync.Mutex
	last  map[string]time.Time // when this process last queued a write for the key
	queue chan usage
}

type usage struct {
	key, method string
	at          time.Time
}

// NewUsageRecorder starts a recorder that writes until ctx ends.
func NewUsageRecorder(ctx context.Context, pool *pgxpool.Pool) *UsageRecorder {
	r := &UsageRecorder{pool: pool, now: clock.Real, last: map[string]time.Time{}, queue: make(chan usage, 256)}
	go r.run(ctx)
	return r
}

// Note records that key was used for method now (real time; usage is not business data). It never
// blocks the call: when the writer is behind, the note is dropped.
func (r *UsageRecorder) Note(key, method string) {
	if r == nil || key == "" {
		return
	}
	now := r.now()
	r.mu.Lock()
	if prev, ok := r.last[key]; ok && now.Sub(prev) < usageEvery {
		r.mu.Unlock()
		return
	}
	r.last[key] = now
	r.mu.Unlock()
	select {
	case r.queue <- usage{key: key, method: method, at: now}:
	default:
	}
}

func (r *UsageRecorder) run(ctx context.Context) {
	for {
		select {
		case <-ctx.Done():
			return
		case u := <-r.queue:
			wctx, cancel := context.WithTimeout(ctx, 5*time.Second)
			_, err := r.pool.Exec(wctx, `INSERT INTO api_key_usage (key_id, last_used_at, last_method) VALUES ($1, $2, $3)
				ON CONFLICT (key_id) DO UPDATE SET last_used_at = GREATEST(api_key_usage.last_used_at, EXCLUDED.last_used_at),
					last_method = EXCLUDED.last_method`, u.key, u.at, u.method)
			cancel()
			if err != nil && ctx.Err() == nil {
				log.Printf("key usage of %s: %v", u.key, err)
			}
		}
	}
}

// UsageInterceptor notes the caller's key after the auth interceptor has accepted it.
func UsageInterceptor(r *UsageRecorder) grpc.UnaryServerInterceptor {
	return func(ctx context.Context, req any, info *grpc.UnaryServerInfo, handler grpc.UnaryHandler) (any, error) {
		if key := KeyFrom(ctx); key.ID != "" {
			r.Note(key.ID, Name(info.FullMethod))
		}
		return handler(ctx, req)
	}
}
