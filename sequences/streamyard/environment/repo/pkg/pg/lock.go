package pg

// Advisory locks: one process at a time for work that must not run twice at once, such as an
// export of a day or an operation of the ledger started by two deploys. The lock is Postgres's,
// so it holds across hosts and is released by the server when the holder's connection goes away
// (a killed process never leaves it behind).
//
// A name maps to one 64-bit key (LockKey). A lock (TryLock, AcquireLock, WithLock) holds a
// connection of the pool until released. Holder says who has it: its pid, its application_name
// (pg.Open sets it to the service's name) and since when.

import (
	"context"
	"errors"
	"fmt"
	"hash/fnv"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

// ErrLocked is a lock another session holds.
var ErrLocked = errors.New("pg: lock held by another session")

// LockKey is the advisory lock key of a name: FNV-1a of "streamyard/" and the name.
func LockKey(name string) int64 {
	h := fnv.New64a()
	h.Write([]byte("streamyard/"))
	h.Write([]byte(name))
	return int64(h.Sum64())
}

// Lock is a session advisory lock held on one connection of a pool.
type Lock struct {
	Name string
	Key  int64
	conn *pgxpool.Conn
}

// TryLock takes the lock if nobody holds it, or returns ErrLocked at once.
func TryLock(ctx context.Context, pool *pgxpool.Pool, name string) (*Lock, error) {
	conn, err := pool.Acquire(ctx)
	if err != nil {
		return nil, err
	}
	key := LockKey(name)
	var ok bool
	if err := conn.QueryRow(ctx, `SELECT pg_try_advisory_lock($1)`, key).Scan(&ok); err != nil {
		conn.Release()
		return nil, err
	}
	if !ok {
		conn.Release()
		return nil, fmt.Errorf("%w: %s", ErrLocked, name)
	}
	return &Lock{Name: name, Key: key, conn: conn}, nil
}

// AcquireLock waits up to wait for the lock, trying every poll (200 ms when 0).
func AcquireLock(ctx context.Context, pool *pgxpool.Pool, name string, wait, poll time.Duration) (*Lock, error) {
	if poll <= 0 {
		poll = 200 * time.Millisecond
	}
	deadline := time.Now().Add(wait)
	for {
		l, err := TryLock(ctx, pool, name)
		if err == nil || !errors.Is(err, ErrLocked) {
			return l, err
		}
		if !time.Now().Before(deadline) {
			return nil, fmt.Errorf("%w (waited %s)", err, wait)
		}
		select {
		case <-ctx.Done():
			return nil, ctx.Err()
		case <-time.After(poll):
		}
	}
}

// Release gives the lock up and returns its connection to the pool. Releasing twice is a no-op.
func (l *Lock) Release(ctx context.Context) error {
	if l == nil || l.conn == nil {
		return nil
	}
	conn := l.conn
	l.conn = nil
	var ok bool
	err := conn.QueryRow(ctx, `SELECT pg_advisory_unlock($1)`, l.Key).Scan(&ok)
	if err != nil {
		// The session may be gone, and the lock with it; do not return a broken connection.
		_ = conn.Conn().Close(ctx)
		conn.Release()
		return err
	}
	conn.Release()
	if !ok {
		return fmt.Errorf("pg: lock %s was not held by this session", l.Name)
	}
	return nil
}

// WithLock runs fn while holding the lock, waiting up to wait for it.
func WithLock(ctx context.Context, pool *pgxpool.Pool, name string, wait time.Duration, fn func(context.Context) error) error {
	l, err := AcquireLock(ctx, pool, name, wait, 0)
	if err != nil {
		return err
	}
	ferr := fn(ctx)
	rerr := l.Release(context.WithoutCancel(ctx))
	if ferr != nil {
		return ferr
	}
	return rerr
}

// LockHolder is the session that holds a lock.
type LockHolder struct {
	PID         int32
	Application string
	Since       *time.Time // when its current transaction or query began
}

// Holder returns who holds the named lock, or nil when nobody does. A bigint key is in pg_locks
// as classid (high 32 bits) and objid (low 32 bits) with objsubid 1.
func Holder(ctx context.Context, pool *pgxpool.Pool, name string) (*LockHolder, error) {
	key := uint64(LockKey(name))
	hi, lo := int64(key>>32), int64(key&0xffffffff)
	var h LockHolder
	err := pool.QueryRow(ctx, `
SELECT l.pid, coalesce(a.application_name, ''), coalesce(a.xact_start, a.query_start, a.backend_start)
FROM pg_locks l LEFT JOIN pg_stat_activity a ON a.pid = l.pid
WHERE l.locktype = 'advisory' AND l.granted AND l.objsubid = 1
  AND l.classid::bigint = $1 AND l.objid::bigint = $2
  AND l.database = (SELECT oid FROM pg_database WHERE datname = current_database())
LIMIT 1`, hi, lo).Scan(&h.PID, &h.Application, &h.Since)
	if IsNoRows(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &h, nil
}
