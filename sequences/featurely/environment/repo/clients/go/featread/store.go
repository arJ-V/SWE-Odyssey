package featread

import (
	"context"
	"sort"
	"sync"

	"featurely/clients/go/featread/resp"
)

// Store is what the reader needs of the online store: pipelined hash reads, a string read and a
// key walk. RedisStore is the real one; MapStore is an in-memory one for tests and tools.
type Store interface {
	// HMGet reads fields of hashes, one round trip for all of them: out[i][j] is reads[i].Fields[j],
	// nil when the field or the key does not exist.
	HMGet(ctx context.Context, reads []HashRead) ([][][]byte, error)
	// Get reads a string key; ok is false when it does not exist.
	Get(ctx context.Context, key string) (value []byte, ok bool, err error)
	// Scan calls fn with every key matching a Redis glob pattern (SCAN MATCH; never KEYS, which the
	// store's users may not run, docs/runbooks/online-store.md). A key may come more than once.
	Scan(ctx context.Context, match string, fn func(key string) error) error
}

// HashRead is one HMGET.
type HashRead struct {
	Key    string
	Fields []string
}

// ScanCount is the COUNT hint of every SCAN step.
const ScanCount = 1000

// --- Redis ------------------------------------------------------------------------------------

// Pool keeps idle connections to one Redis for reuse; a connection that broke is dropped.
type Pool struct {
	opts resp.Options
	idle chan *resp.Conn
	dial func(ctx context.Context, opts resp.Options) (*resp.Conn, error)
}

// NewPool is a pool that keeps up to size idle connections.
func NewPool(opts resp.Options, size int) *Pool {
	if size < 1 {
		size = 1
	}
	return &Pool{opts: opts, idle: make(chan *resp.Conn, size), dial: resp.Dial}
}

func (p *Pool) get(ctx context.Context) (*resp.Conn, error) {
	select {
	case c := <-p.idle:
		return c, nil
	default:
		return p.dial(ctx, p.opts)
	}
}

func (p *Pool) put(c *resp.Conn) {
	if c.Err() != nil {
		return
	}
	select {
	case p.idle <- c:
	default:
		c.Close()
	}
}

// Close closes the idle connections.
func (p *Pool) Close() {
	for {
		select {
		case c := <-p.idle:
			c.Close()
		default:
			return
		}
	}
}

// RedisStore is the online store in Redis.
type RedisStore struct {
	Pool *Pool
}

// OpenRedis is a RedisStore for a redis:// URL (featurely/config.py's form).
func OpenRedis(url string, poolSize int) (*RedisStore, error) {
	opts, err := resp.ParseURL(url)
	if err != nil {
		return nil, err
	}
	return &RedisStore{Pool: NewPool(opts, poolSize)}, nil
}

func (s *RedisStore) with(ctx context.Context, fn func(*resp.Conn) error) error {
	c, err := s.Pool.get(ctx)
	if err != nil {
		return err
	}
	defer s.Pool.put(c)
	return fn(c)
}

// HMGet implements Store.
func (s *RedisStore) HMGet(ctx context.Context, reads []HashRead) ([][][]byte, error) {
	if len(reads) == 0 {
		return nil, nil
	}
	cmds := make([][]string, len(reads))
	for i, r := range reads {
		cmds[i] = resp.HMGetCmd(r.Key, r.Fields...)
	}
	out := make([][][]byte, len(reads))
	err := s.with(ctx, func(c *resp.Conn) error {
		replies, err := c.Pipeline(ctx, cmds)
		if err != nil {
			return err
		}
		for i, reply := range replies {
			if out[i], err = resp.Bulks(reply); err != nil {
				return err
			}
		}
		return nil
	})
	return out, err
}

// Get implements Store.
func (s *RedisStore) Get(ctx context.Context, key string) (value []byte, ok bool, err error) {
	err = s.with(ctx, func(c *resp.Conn) error {
		value, ok, err = c.Get(ctx, key)
		return err
	})
	return value, ok, err
}

// Scan implements Store.
func (s *RedisStore) Scan(ctx context.Context, match string, fn func(string) error) error {
	return s.with(ctx, func(c *resp.Conn) error {
		cursor := "0"
		for {
			next, keys, err := c.Scan(ctx, cursor, match, ScanCount)
			if err != nil {
				return err
			}
			for _, k := range keys {
				if err := fn(k); err != nil {
					return err
				}
			}
			if next == "0" {
				return nil
			}
			cursor = next
		}
	})
}

// Close closes the pool's idle connections.
func (s *RedisStore) Close() { s.Pool.Close() }

// --- in memory ----------------------------------------------------------------------------------

// MapStore is an online store in memory: hashes and strings. Scan matches patterns as Redis does.
type MapStore struct {
	mu      sync.Mutex
	Hashes  map[string]map[string][]byte
	Strings map[string][]byte
}

// NewMapStore is an empty MapStore.
func NewMapStore() *MapStore {
	return &MapStore{Hashes: map[string]map[string][]byte{}, Strings: map[string][]byte{}}
}

// HSet sets a field of a hash.
func (m *MapStore) HSet(key, field string, value []byte) {
	m.mu.Lock()
	defer m.mu.Unlock()
	h := m.Hashes[key]
	if h == nil {
		h = map[string][]byte{}
		m.Hashes[key] = h
	}
	h[field] = append([]byte(nil), value...)
}

// Set sets a string key.
func (m *MapStore) Set(key string, value []byte) {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.Strings[key] = append([]byte(nil), value...)
}

// HMGet implements Store.
func (m *MapStore) HMGet(_ context.Context, reads []HashRead) ([][][]byte, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := make([][][]byte, len(reads))
	for i, r := range reads {
		out[i] = make([][]byte, len(r.Fields))
		for j, f := range r.Fields {
			if v, ok := m.Hashes[r.Key][f]; ok {
				out[i][j] = append([]byte(nil), v...)
			}
		}
	}
	return out, nil
}

// Get implements Store.
func (m *MapStore) Get(_ context.Context, key string) ([]byte, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	v, ok := m.Strings[key]
	return append([]byte(nil), v...), ok, nil
}

// Scan implements Store, in key order.
func (m *MapStore) Scan(ctx context.Context, match string, fn func(string) error) error {
	m.mu.Lock()
	var keys []string
	for k := range m.Hashes {
		keys = append(keys, k)
	}
	for k := range m.Strings {
		keys = append(keys, k)
	}
	m.mu.Unlock()
	sort.Strings(keys)
	for _, k := range keys {
		if err := ctx.Err(); err != nil {
			return err
		}
		if match == "" || GlobMatch(match, k) {
			if err := fn(k); err != nil {
				return err
			}
		}
	}
	return nil
}

// GlobMatch matches a key against a Redis glob pattern as SCAN MATCH does (Redis's stringmatchlen):
// `*` any run, `?` any byte, `[abc]`, `[^abc]`, `[a-z]`, and `\` taking the next byte literally.
func GlobMatch(pattern, key string) bool {
	p, s := 0, 0
	for p < len(pattern) {
		switch pattern[p] {
		case '*':
			for p+1 < len(pattern) && pattern[p+1] == '*' {
				p++
			}
			if p+1 == len(pattern) {
				return true
			}
			for i := s; i <= len(key); i++ {
				if GlobMatch(pattern[p+1:], key[i:]) {
					return true
				}
			}
			return false
		case '?':
			if s >= len(key) {
				return false
			}
			s++
		case '[':
			if s >= len(key) {
				return false
			}
			next, ok := matchClass(pattern, p+1, key[s])
			if !ok {
				return false
			}
			p = next
			s++
			continue
		case '\\':
			if p+1 < len(pattern) {
				p++
			}
			fallthrough
		default:
			if s >= len(key) || pattern[p] != key[s] {
				return false
			}
			s++
		}
		p++
	}
	return s == len(key)
}

// matchClass reads a [...] class starting after its '[' and reports whether c is in it, and the
// index just past the class's ']' (or the pattern's end, as Redis treats an unclosed class).
func matchClass(pattern string, p int, c byte) (int, bool) {
	not := p < len(pattern) && pattern[p] == '^'
	if not {
		p++
	}
	match := false
	for p < len(pattern) && pattern[p] != ']' {
		switch {
		case pattern[p] == '\\' && p+1 < len(pattern):
			p++
			if pattern[p] == c {
				match = true
			}
		case p+2 < len(pattern) && pattern[p+1] == '-' && pattern[p+2] != ']':
			lo, hi := pattern[p], pattern[p+2]
			if lo > hi {
				lo, hi = hi, lo
			}
			if c >= lo && c <= hi {
				match = true
			}
			p += 2
		default:
			if pattern[p] == c {
				match = true
			}
		}
		p++
	}
	if p < len(pattern) {
		p++ // the ']'
	}
	return p, match != not
}
