package worker

import (
	"context"
	"sync"

	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/internal/store"
)

// Versioned configuration (ADR 0001). A worker keeps the endpoints and subscriptions it has used
// in memory. Every job carries the versions the fan-out read; when the cached copy is older, the
// loader below reads it again before the job is sent. A broadcast on relay.changes.<kind> only
// pre-warms the cache. So a change committed before an event is fanned out is always used.

// EndpointConfig is what a worker needs of an endpoint.
type EndpointConfig struct {
	ID          string
	TenantID    string
	URL         string
	RetryTier   string
	Disabled    bool
	SecretKeyID string
	Secret      string
	Version     int64
}

// SubscriptionConfig is what a worker needs of a subscription.
type SubscriptionConfig struct {
	ID         string
	TenantID   string
	EndpointID string
	Paused     bool
	Deleted    bool
	Version    int64
}

// Cache holds versioned configuration.
type Cache struct {
	pool          *pgxpool.Pool
	mu            sync.Mutex
	endpoints     map[string]EndpointConfig
	subscriptions map[string]SubscriptionConfig
}

// NewCache makes an empty cache.
func NewCache(pool *pgxpool.Pool) *Cache {
	return &Cache{pool: pool, endpoints: map[string]EndpointConfig{}, subscriptions: map[string]SubscriptionConfig{}}
}

// Endpoint is the endpoint at version or newer.
func (c *Cache) Endpoint(ctx context.Context, id string, version int64) (EndpointConfig, error) {
	c.mu.Lock()
	e, ok := c.endpoints[id]
	c.mu.Unlock()
	if ok && e.Version >= version {
		return e, nil
	}
	e, err := LoadEndpoint(ctx, c.pool, id)
	if err != nil {
		return EndpointConfig{}, err
	}
	c.mu.Lock()
	if cur, ok := c.endpoints[id]; !ok || cur.Version <= e.Version {
		c.endpoints[id] = e
	}
	c.mu.Unlock()
	return e, nil
}

// Subscription is the subscription at version or newer.
func (c *Cache) Subscription(ctx context.Context, id string, version int64) (SubscriptionConfig, error) {
	c.mu.Lock()
	s, ok := c.subscriptions[id]
	c.mu.Unlock()
	if ok && s.Version >= version {
		return s, nil
	}
	s, err := LoadSubscription(ctx, c.pool, id)
	if err != nil {
		return SubscriptionConfig{}, err
	}
	c.mu.Lock()
	if cur, ok := c.subscriptions[id]; !ok || cur.Version <= s.Version {
		c.subscriptions[id] = s
	}
	c.mu.Unlock()
	return s, nil
}

// Prewarm loads a changed endpoint or subscription ahead of the jobs that need it.
func (c *Cache) Prewarm(ctx context.Context, aggregate, id string, version int64) {
	switch aggregate {
	case "endpoint":
		_, _ = c.Endpoint(ctx, id, version)
	case "subscription":
		_, _ = c.Subscription(ctx, id, version)
	}
}

// LoadEndpoint is the loader of an endpoint: its row and its signing secret, opened. Replays
// (internal/api) load through it too.
func LoadEndpoint(ctx context.Context, q store.Querier, id string) (EndpointConfig, error) {
	e, err := store.GetEndpoint(ctx, q, id)
	if err != nil {
		return EndpointConfig{}, err
	}
	keyID, secret, err := store.EndpointSecret(ctx, q, id)
	if err != nil {
		return EndpointConfig{}, err
	}
	return EndpointConfig{ID: e.ID, TenantID: e.TenantID, URL: e.URL, RetryTier: e.RetryTier, Disabled: e.Disabled,
		SecretKeyID: keyID, Secret: secret, Version: e.Version}, nil
}

// LoadSubscription is the loader of a subscription: its row.
func LoadSubscription(ctx context.Context, q store.Querier, id string) (SubscriptionConfig, error) {
	var s SubscriptionConfig
	err := q.QueryRow(ctx, `SELECT id, tenant_id, endpoint_id, paused, deleted_at IS NOT NULL, version
		FROM subscriptions WHERE id = $1`, id).Scan(&s.ID, &s.TenantID, &s.EndpointID, &s.Paused, &s.Deleted, &s.Version)
	if err != nil {
		return SubscriptionConfig{}, err
	}
	return s, nil
}
