// Package resp is a small Redis client: RESP2 over one TCP connection, with pipelining, for the few
// read commands a direct reader of the online store sends (HMGET, HGETALL, GET, SCAN).
//
// It exists so that featread has no dependencies: Risk's order service vendors featread as source,
// and its build has no module proxy. It is not a general Redis client: no pub/sub, no cluster, no
// RESP3, no reconnect. A Conn is used by one goroutine at a time; a service that reads concurrently
// keeps a pool of them (featread.Pool).
package resp

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"io"
	"net"
	"net/url"
	"strconv"
	"strings"
	"time"
)

// Reply is one RESP2 reply.
type Reply struct {
	Kind  Kind
	Str   string  // simple string, error text
	Int   int64   // integer
	Bulk  []byte  // bulk string; nil for a null bulk
	Array []Reply // array; nil for a null array
}

// Kind of a reply.
type Kind byte

const (
	KindSimple  Kind = '+'
	KindError   Kind = '-'
	KindInt     Kind = ':'
	KindBulk    Kind = '$'
	KindArray   Kind = '*'
	maxBulkSize      = 512 << 20
)

// IsNil reports whether the reply is a null bulk string or a null array.
func (r Reply) IsNil() bool {
	return (r.Kind == KindBulk && r.Bulk == nil) || (r.Kind == KindArray && r.Array == nil)
}

// Error is an error reply from the server.
type Error struct{ Message string }

func (e *Error) Error() string { return "redis: " + e.Message }

// ErrProtocol is returned when the server sends something that is not RESP2.
var ErrProtocol = errors.New("redis: protocol error")

// Options of a connection.
type Options struct {
	Addr     string // host:port
	Username string // an ACL user; empty for the default user
	Password string
	DB       int
	Timeout  time.Duration // per round trip; 0 is 10 seconds
}

// ParseURL reads redis://[user[:password]@]host[:port][/db], the form FEATURELY_REDIS_URL and
// FEATURELY_REDIS_URL_FILE hold (featurely/config.py).
func ParseURL(raw string) (Options, error) {
	u, err := url.Parse(strings.TrimSpace(raw))
	if err != nil {
		return Options{}, err
	}
	if u.Scheme != "redis" {
		return Options{}, fmt.Errorf("redis url: scheme %q (want redis://)", u.Scheme)
	}
	host := u.Hostname()
	if host == "" {
		host = "localhost"
	}
	port := u.Port()
	if port == "" {
		port = "6379"
	}
	opts := Options{Addr: net.JoinHostPort(host, port)}
	if u.User != nil {
		opts.Username = u.User.Username()
		opts.Password, _ = u.User.Password()
		if _, set := u.User.Password(); !set {
			// redis://password@host: a password for the default user, as redis-py reads it.
			opts.Password, opts.Username = opts.Username, ""
		}
	}
	if path := strings.Trim(u.Path, "/"); path != "" {
		db, err := strconv.Atoi(path)
		if err != nil || db < 0 {
			return Options{}, fmt.Errorf("redis url: database %q", path)
		}
		opts.DB = db
	}
	if q := u.Query().Get("db"); q != "" {
		db, err := strconv.Atoi(q)
		if err != nil || db < 0 {
			return Options{}, fmt.Errorf("redis url: database %q", q)
		}
		opts.DB = db
	}
	return opts, nil
}

// Conn is one connection.
type Conn struct {
	nc      net.Conn
	r       *bufio.Reader
	w       *bufio.Writer
	timeout time.Duration
	broken  error
}

// Dial connects, authenticates and selects the database.
func Dial(ctx context.Context, opts Options) (*Conn, error) {
	var d net.Dialer
	nc, err := d.DialContext(ctx, "tcp", opts.Addr)
	if err != nil {
		return nil, err
	}
	c := NewConn(nc, opts.Timeout)
	if opts.Password != "" || opts.Username != "" {
		args := []string{"AUTH", opts.Password}
		if opts.Username != "" {
			args = []string{"AUTH", opts.Username, opts.Password}
		}
		if _, err := c.Do(ctx, args...); err != nil {
			nc.Close()
			return nil, err
		}
	}
	if opts.DB != 0 {
		if _, err := c.Do(ctx, "SELECT", strconv.Itoa(opts.DB)); err != nil {
			nc.Close()
			return nil, err
		}
	}
	return c, nil
}

// DialURL is Dial of ParseURL.
func DialURL(ctx context.Context, raw string) (*Conn, error) {
	opts, err := ParseURL(raw)
	if err != nil {
		return nil, err
	}
	return Dial(ctx, opts)
}

// NewConn wraps an established connection (tests use net.Pipe).
func NewConn(nc net.Conn, timeout time.Duration) *Conn {
	if timeout <= 0 {
		timeout = 10 * time.Second
	}
	return &Conn{nc: nc, r: bufio.NewReader(nc), w: bufio.NewWriter(nc), timeout: timeout}
}

// Close closes the connection.
func (c *Conn) Close() error { return c.nc.Close() }

// Err is the error that broke the connection, if one did: after a network or protocol error the
// connection's replies can no longer be matched to its commands, and every later call fails.
func (c *Conn) Err() error { return c.broken }

// Do sends one command and reads its reply. An error reply comes back as *Error.
func (c *Conn) Do(ctx context.Context, args ...string) (Reply, error) {
	replies, err := c.Pipeline(ctx, [][]string{args})
	if err != nil {
		return Reply{}, err
	}
	if replies[0].Kind == KindError {
		return replies[0], &Error{replies[0].Str}
	}
	return replies[0], nil
}

// Pipeline sends commands in one write and reads their replies in order. Error replies are
// returned as replies (Kind KindError), not as the error, so one bad command does not hide the
// others' answers.
func (c *Conn) Pipeline(ctx context.Context, cmds [][]string) ([]Reply, error) {
	if c.broken != nil {
		return nil, c.broken
	}
	if len(cmds) == 0 {
		return nil, nil
	}
	deadline := time.Now().Add(c.timeout)
	if d, ok := ctx.Deadline(); ok && d.Before(deadline) {
		deadline = d
	}
	if err := c.nc.SetDeadline(deadline); err != nil {
		return nil, c.fail(err)
	}
	stop := context.AfterFunc(ctx, func() { c.nc.SetDeadline(time.Unix(1, 0)) })
	defer stop()
	for _, args := range cmds {
		if err := writeCommand(c.w, args); err != nil {
			return nil, c.fail(err)
		}
	}
	if err := c.w.Flush(); err != nil {
		return nil, c.fail(ctxErr(ctx, err))
	}
	out := make([]Reply, len(cmds))
	for i := range cmds {
		reply, err := readReply(c.r)
		if err != nil {
			return nil, c.fail(ctxErr(ctx, err))
		}
		out[i] = reply
	}
	return out, nil
}

func ctxErr(ctx context.Context, err error) error {
	if ctx.Err() != nil {
		return ctx.Err()
	}
	return err
}

func (c *Conn) fail(err error) error {
	c.broken = err
	c.nc.Close()
	return err
}

func writeCommand(w *bufio.Writer, args []string) error {
	if len(args) == 0 {
		return errors.New("redis: empty command")
	}
	fmt.Fprintf(w, "*%d\r\n", len(args))
	for _, a := range args {
		fmt.Fprintf(w, "$%d\r\n", len(a))
		w.WriteString(a)
		if _, err := w.WriteString("\r\n"); err != nil {
			return err
		}
	}
	return nil
}

func readLine(r *bufio.Reader) (string, error) {
	line, err := r.ReadString('\n')
	if err != nil {
		return "", err
	}
	if len(line) < 2 || line[len(line)-2] != '\r' {
		return "", fmt.Errorf("%w: line without CRLF", ErrProtocol)
	}
	return line[:len(line)-2], nil
}

func readReply(r *bufio.Reader) (Reply, error) {
	line, err := readLine(r)
	if err != nil {
		return Reply{}, err
	}
	if line == "" {
		return Reply{}, fmt.Errorf("%w: empty line", ErrProtocol)
	}
	kind, rest := Kind(line[0]), line[1:]
	switch kind {
	case KindSimple, KindError:
		return Reply{Kind: kind, Str: rest}, nil
	case KindInt:
		n, err := strconv.ParseInt(rest, 10, 64)
		if err != nil {
			return Reply{}, fmt.Errorf("%w: integer %q", ErrProtocol, rest)
		}
		return Reply{Kind: kind, Int: n}, nil
	case KindBulk:
		n, err := strconv.Atoi(rest)
		if err != nil || n < -1 || n > maxBulkSize {
			return Reply{}, fmt.Errorf("%w: bulk length %q", ErrProtocol, rest)
		}
		if n == -1 {
			return Reply{Kind: kind}, nil
		}
		buf := make([]byte, n+2)
		if _, err := io.ReadFull(r, buf); err != nil {
			return Reply{}, err
		}
		if buf[n] != '\r' || buf[n+1] != '\n' {
			return Reply{}, fmt.Errorf("%w: bulk without CRLF", ErrProtocol)
		}
		return Reply{Kind: kind, Bulk: buf[:n:n]}, nil
	case KindArray:
		n, err := strconv.Atoi(rest)
		if err != nil || n < -1 {
			return Reply{}, fmt.Errorf("%w: array length %q", ErrProtocol, rest)
		}
		if n == -1 {
			return Reply{Kind: kind}, nil
		}
		items := make([]Reply, n)
		for i := range items {
			if items[i], err = readReply(r); err != nil {
				return Reply{}, err
			}
		}
		return Reply{Kind: kind, Array: items}, nil
	}
	return Reply{}, fmt.Errorf("%w: reply type %q", ErrProtocol, line[0])
}

// --- commands ---------------------------------------------------------------------------------

// Bulks is an array reply of bulk strings, nil entries for null bulks (HMGET).
func Bulks(r Reply) ([][]byte, error) {
	if r.Kind == KindError {
		return nil, &Error{r.Str}
	}
	if r.Kind != KindArray {
		return nil, fmt.Errorf("%w: want an array, got %q", ErrProtocol, r.Kind)
	}
	out := make([][]byte, len(r.Array))
	for i, item := range r.Array {
		if item.Kind != KindBulk {
			return nil, fmt.Errorf("%w: want bulk strings", ErrProtocol)
		}
		out[i] = item.Bulk
	}
	return out, nil
}

// HashOf is an HGETALL reply as a map.
func HashOf(r Reply) (map[string][]byte, error) {
	items, err := Bulks(r)
	if err != nil {
		return nil, err
	}
	if len(items)%2 != 0 {
		return nil, fmt.Errorf("%w: odd HGETALL reply", ErrProtocol)
	}
	out := make(map[string][]byte, len(items)/2)
	for i := 0; i < len(items); i += 2 {
		out[string(items[i])] = items[i+1]
	}
	return out, nil
}

// HMGetCmd is the command HMGET key field...
func HMGetCmd(key string, fields ...string) []string {
	return append([]string{"HMGET", key}, fields...)
}

// Get is GET key; ok is false when the key does not exist.
func (c *Conn) Get(ctx context.Context, key string) (value []byte, ok bool, err error) {
	r, err := c.Do(ctx, "GET", key)
	if err != nil {
		return nil, false, err
	}
	if r.Kind != KindBulk {
		return nil, false, fmt.Errorf("%w: GET gave %q", ErrProtocol, r.Kind)
	}
	return r.Bulk, r.Bulk != nil, nil
}

// HGetAll is HGETALL key.
func (c *Conn) HGetAll(ctx context.Context, key string) (map[string][]byte, error) {
	r, err := c.Do(ctx, "HGETALL", key)
	if err != nil {
		return nil, err
	}
	return HashOf(r)
}

// Scan is one SCAN step: the next cursor ("0" when the walk is done) and the keys of this step.
func (c *Conn) Scan(ctx context.Context, cursor, match string, count int) (string, []string, error) {
	args := []string{"SCAN", cursor}
	if match != "" {
		args = append(args, "MATCH", match)
	}
	if count > 0 {
		args = append(args, "COUNT", strconv.Itoa(count))
	}
	r, err := c.Do(ctx, args...)
	if err != nil {
		return "", nil, err
	}
	if r.Kind != KindArray || len(r.Array) != 2 || r.Array[0].Kind != KindBulk {
		return "", nil, fmt.Errorf("%w: SCAN reply", ErrProtocol)
	}
	found, err := Bulks(r.Array[1])
	if err != nil {
		return "", nil, err
	}
	keys := make([]string, len(found))
	for i, k := range found {
		keys[i] = string(k)
	}
	return string(r.Array[0].Bulk), keys, nil
}
