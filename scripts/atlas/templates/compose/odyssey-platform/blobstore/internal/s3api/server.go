// Package s3api is the store: an S3 subset over a read-only seed and a writable data directory,
// with the house extensions under /_blob/ (docs/design/PLATFORM-BLOBSTORE.md).
package s3api

import (
	"errors"
	"fmt"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"odyssey/blobstore/internal/index"
	"odyssey/blobstore/internal/seed"
)

// Config of a store.
type Config struct {
	SeedDir   string // "" only in generator mode: start empty
	DataDir   string
	KeysPath  string
	Budget    int64 // bytes the data directory may hold; 0: the file system's size less a reserve
	Generator bool
	AdminKey  *seed.Key // generator mode only
	Epoch     time.Time // generator mode without a seed
	Capacity  int64     // generator mode without a seed
	Logf      func(format string, args ...any)
}

// Server is the store.
type Server struct {
	cfg  Config
	logf func(string, ...any)

	// Immutable after Load.
	base       map[string]*index.Bucket
	seedSHA    map[string]bool
	seedDigest string
	epoch      time.Time
	capacity   int64
	static     map[string]seed.Key

	mu        sync.RWMutex // the store-wide lock: every mutation holds it
	gen       uint64       // incremented by Reset; a request that started earlier cannot commit
	buckets   map[string]*index.Bucket
	refs      map[string]int // live content file (by SHA-256) -> entries naming it
	uploads   map[string]*upload
	uploadSeq int64
	mutations int64 // the logical clock: epoch + mutations milliseconds
	journal   []journalRec
	acct      *account

	keysMu  sync.RWMutex
	dynamic map[string]seed.Key

	requests atomic.Uint64
	ready    atomic.Bool
}

// New loads the seed and prepares the data directory; the store is ready when it returns.
func New(cfg Config) (*Server, error) {
	if cfg.Logf == nil {
		cfg.Logf = log.Printf
	}
	s := &Server{cfg: cfg, logf: cfg.Logf, base: map[string]*index.Bucket{}, seedSHA: map[string]bool{},
		static: map[string]seed.Key{}, dynamic: map[string]seed.Key{}}
	if cfg.SeedDir != "" {
		if err := s.loadSeed(); err != nil {
			return nil, fmt.Errorf("seed %s: %w", cfg.SeedDir, err)
		}
	} else {
		if !cfg.Generator {
			return nil, errors.New("a seed is required outside generator mode")
		}
		s.epoch, s.capacity = cfg.Epoch.UTC().Truncate(time.Millisecond), cfg.Capacity
		s.seedDigest = index.Digest(nil)
	}
	budget := cfg.Budget
	if budget == 0 {
		size, err := fsSize(cfg.DataDir)
		if err != nil {
			return nil, err
		}
		budget = size - reserveBytes
	}
	if budget <= 0 {
		return nil, fmt.Errorf("data directory %s: no room for a write budget", cfg.DataDir)
	}
	s.cfg.Budget = budget
	if err := s.resetState(); err != nil {
		return nil, err
	}
	if err := s.ReloadKeys(); err != nil {
		s.logf("keys: %v (starting with the seed's static keys only)", err)
	}
	s.ready.Store(true)
	return s, nil
}

func (s *Server) loadSeed() error {
	st, err := seed.ReadStore(s.cfg.SeedDir)
	if err != nil {
		return err
	}
	if s.epoch, err = index.ParseTime(st.Epoch); err != nil {
		return fmt.Errorf("epoch: %w", err)
	}
	s.capacity = st.CapacityBytes
	for _, k := range st.Keys {
		s.static[k.AccessKey] = k
	}
	for _, b := range st.Buckets {
		if !validBucketName(b.Name) || strings.Contains(b.Name, "--") {
			return fmt.Errorf("bucket %q: not a valid seed bucket name", b.Name)
		}
		created, err := index.ParseTime(b.Created)
		if err != nil {
			return fmt.Errorf("bucket %s: %w", b.Name, err)
		}
		if s.base[b.Name] != nil {
			return fmt.Errorf("bucket %s appears twice", b.Name)
		}
		s.base[b.Name] = index.NewBucket(b.Name, created, "")
	}
	count := 0
	err = seed.ReadObjects(s.cfg.SeedDir, func(o seed.Object) error {
		b := s.base[o.Bucket]
		if b == nil {
			return fmt.Errorf("object %q in bucket %q, which store.json does not list", o.Key, o.Bucket)
		}
		lm, err := index.ParseTime(o.LastModified)
		if err != nil {
			return err
		}
		ct := o.ContentType
		if ct == "" {
			ct = defaultContentType
		}
		e := &index.Entry{Size: o.Size, ETag: o.ETag, MD5: o.MD5, SHA256: o.SHA256, ContentType: ct,
			Meta: o.Meta, Checksums: o.Checksums, LastModified: lm}
		s.seedSHA[o.SHA256] = true
		count++
		return b.AppendSorted(o.Key, e)
	})
	if err != nil {
		return err
	}
	s.seedDigest = index.Digest(s.baseList())
	if st.Digest != s.seedDigest {
		return fmt.Errorf("the objects digest to %s, store.json records %s", s.seedDigest, st.Digest)
	}
	s.logf("seed loaded: %d buckets, %d objects, digest %s", len(s.base), count, s.seedDigest[:16])
	return nil
}

func (s *Server) baseList() []*index.Bucket {
	out := make([]*index.Bucket, 0, len(s.base))
	for _, b := range s.base {
		out = append(out, b)
	}
	return out
}

// resetState puts the mutable state back to the seed: the index, the logical clock, the
// request counter, uploads, the journal and the data directory. The caller holds s.mu (or runs
// before serving).
func (s *Server) resetState() error {
	s.gen++
	s.buckets = make(map[string]*index.Bucket, len(s.base))
	for name, b := range s.base {
		s.buckets[name] = b.Copy(b.Name, b.Created, "")
	}
	s.refs = map[string]int{}
	s.uploads = map[string]*upload{}
	s.uploadSeq, s.mutations, s.journal = 0, 0, nil
	s.acct = &account{budget: s.cfg.Budget}
	s.requests.Store(0)
	for _, sub := range []string{"objects", "mpu", "tmp"} {
		dir := filepath.Join(s.cfg.DataDir, sub)
		if err := os.RemoveAll(dir); err != nil {
			return err
		}
		if err := os.MkdirAll(dir, 0o700); err != nil {
			return err
		}
	}
	return nil
}

// Reset restores the seed in place (the same state a restart gives). Unless keepKeys, the keys
// loaded from the keys file are dropped and the file removed, as a restart's empty tmpfs does.
func (s *Server) Reset(keepKeys bool) (string, error) {
	s.ready.Store(false)
	defer s.ready.Store(true)
	s.mu.Lock()
	err := s.resetState()
	digest := s.digestLocked()
	s.mu.Unlock()
	if err != nil {
		return "", err
	}
	if !keepKeys {
		s.keysMu.Lock()
		s.dynamic = map[string]seed.Key{}
		s.keysMu.Unlock()
		if s.cfg.KeysPath != "" {
			os.Remove(s.cfg.KeysPath)
		}
	}
	s.logf("reset to seed: digest %s", digest[:16])
	return digest, nil
}

// SeedDigest is the digest the seed records.
func (s *Server) SeedDigest() string { return s.seedDigest }

func (s *Server) digestLocked() string {
	list := make([]*index.Bucket, 0, len(s.buckets))
	for _, b := range s.buckets {
		list = append(list, b)
	}
	return index.Digest(list)
}

// ReloadKeys replaces the keys from the keys file (a missing file means none). On an error the
// previous keys stay.
func (s *Server) ReloadKeys() error {
	if s.cfg.KeysPath == "" {
		return nil
	}
	raw, err := os.ReadFile(s.cfg.KeysPath)
	var keys []seed.Key
	switch {
	case errors.Is(err, os.ErrNotExist):
	case err != nil:
		return err
	default:
		if keys, err = seed.ParseKeys(raw); err != nil {
			return err
		}
	}
	next := make(map[string]seed.Key, len(keys))
	for _, k := range keys {
		if _, clash := s.static[k.AccessKey]; clash || (s.cfg.AdminKey != nil && k.AccessKey == s.cfg.AdminKey.AccessKey) {
			return fmt.Errorf("access key %s is a static key of the seed", k.AccessKey)
		}
		next[k.AccessKey] = k
	}
	s.keysMu.Lock()
	s.dynamic = next
	s.keysMu.Unlock()
	s.logf("keys reloaded: %d keys from %s", len(next), s.cfg.KeysPath)
	return nil
}

func (s *Server) lookupKey(ak string) (seed.Key, bool, bool) {
	if a := s.cfg.AdminKey; a != nil && ak == a.AccessKey {
		return *a, true, true
	}
	if k, ok := s.static[ak]; ok {
		return k, false, true
	}
	s.keysMu.RLock()
	defer s.keysMu.RUnlock()
	k, ok := s.dynamic[ak]
	return k, false, ok
}

// tick advances the logical clock by one mutation and returns its sequence number and time.
// The caller holds s.mu.
func (s *Server) tick() (int64, time.Time) {
	s.mutations++
	return s.mutations, s.epoch.Add(time.Duration(s.mutations) * time.Millisecond)
}

// record appends a journal entry; the caller holds s.mu and has called tick.
func (s *Server) record(q *request, seq int64, at time.Time, op, bucket, key string, e *index.Entry, source string) {
	j := journalRec{seq: seq, at: at, accessKey: q.accessKey, op: op, bucket: bucket, key: key, source: source}
	if e != nil {
		j.etag, j.size = e.ETag, e.Size
	}
	s.journal = append(s.journal, j)
}

// journalRec is a journal entry as kept (JournalEntry is its JSON form).
type journalRec struct {
	seq                                      int64
	at                                       time.Time
	accessKey, op, bucket, key, etag, source string
	size                                     int64
}

func (j journalRec) entry() JournalEntry {
	return JournalEntry{Seq: j.seq, Time: index.FormatTime(j.at), AccessKey: j.accessKey, Op: j.op, Bucket: j.bucket,
		Key: j.key, ETag: j.etag, Size: j.size, Source: j.source}
}

// JournalEntry is one mutation since the start.
type JournalEntry struct {
	Seq       int64  `json:"seq"`
	Time      string `json:"time"`
	AccessKey string `json:"access_key"`
	Op        string `json:"op"`
	Bucket    string `json:"bucket"`
	Key       string `json:"key,omitempty"`
	ETag      string `json:"etag,omitempty"`
	Size      int64  `json:"size"`
	Source    string `json:"source,omitempty"`
}

// ref and unref count the entries naming a live content file; the caller holds s.mu.
func (s *Server) ref(e *index.Entry) {
	if e != nil && e.Live {
		s.refs[e.SHA256]++
	}
}

func (s *Server) unref(e *index.Entry) {
	if e == nil || !e.Live {
		return
	}
	s.refs[e.SHA256]--
	if s.refs[e.SHA256] <= 0 {
		delete(s.refs, e.SHA256)
		if os.Remove(s.contentPath(e)) == nil {
			s.acct.release(pages(e.Size))
		}
	}
}

// contentPath is where an entry's bytes are: the data directory for content written since the
// start, the seed otherwise (derived, not stored, to keep the index small).
func (s *Server) contentPath(e *index.Entry) string {
	if e.Live {
		return s.livePath(e.SHA256)
	}
	return seed.DataPath(s.cfg.SeedDir, e.SHA256)
}

// livePath is a content file on the data directory: objects/<aa>/<sha256>.
func (s *Server) livePath(sha string) string {
	return filepath.Join(s.cfg.DataDir, "objects", sha[:2], sha)
}

// Ready reports whether the store answers.
func (s *Server) Ready() bool { return s.ready.Load() }

type request struct {
	s         *Server
	w         http.ResponseWriter
	r         *http.Request
	requestID string
	gen       uint64
	acct      *account
	accessKey string
	key       seed.Key
	admin     bool
	auth      *authState
	bucket    string
	object    string
}

func (q *request) can(grant, bucket string) bool {
	if q.admin {
		return true
	}
	g := q.key.Grants
	switch grant {
	case "read":
		return seed.Match(g.Read, bucket)
	case "list":
		return seed.Match(g.List, bucket)
	case "write":
		return seed.Match(g.Write, bucket)
	case "delete":
		return seed.Match(g.Delete, bucket)
	case "create":
		return seed.Match(g.Create, bucket)
	case "any":
		return seed.Match(g.Read, bucket) || seed.Match(g.List, bucket) || seed.Match(g.Write, bucket) ||
			seed.Match(g.Delete, bucket) || seed.Match(g.Create, bucket)
	case "journal":
		return g.Journal
	}
	return false
}

// ServeHTTP answers one request.
func (s *Server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	// Readiness probes (the Docker healthcheck, every second) do not advance the request counter,
	// so RequestIds stay a function of the clients' request sequence.
	var n uint64
	if r.URL.Path == "/_blob/ready" {
		n = s.requests.Load()
	} else {
		n = s.requests.Add(1)
	}
	s.mu.RLock()
	gen, acct := s.gen, s.acct
	s.mu.RUnlock()
	q := &request{s: s, w: w, r: r, requestID: fmt.Sprintf("%016X", n), gen: gen, acct: acct}
	h := w.Header()
	h.Set("Server", "odyssey-blobstore")
	h.Set("X-Amz-Request-Id", q.requestID)
	h.Set("X-Amz-Id-2", HostID)
	path := r.URL.Path
	if strings.HasPrefix(path, "/_blob/") {
		s.house(q, strings.TrimPrefix(path, "/_blob/"))
		return
	}
	if !s.ready.Load() {
		q.fail(apiErr("ServiceUnavailable"))
		return
	}
	if e := s.authenticate(q); e != nil {
		q.fail(e)
		return
	}
	if !strings.HasPrefix(path, "/") {
		q.fail(apiErr("InvalidRequest", "Only path-style addressing is supported."))
		return
	}
	if host := hostName(r.Host); strings.Contains(host, ".") && !looksLikeIP(host) {
		label, _, _ := strings.Cut(host, ".")
		s.mu.RLock()
		_, isBucket := s.buckets[label]
		s.mu.RUnlock()
		if isBucket {
			q.fail(apiErr("NotImplemented", "Virtual-host addressing is not supported; use path style."))
			return
		}
	}
	q.bucket, q.object, _ = strings.Cut(strings.TrimPrefix(path, "/"), "/")
	switch {
	case q.bucket == "":
		if r.Method != http.MethodGet {
			q.fail(apiErr("MethodNotAllowed"))
			return
		}
		s.listBuckets(q)
	case q.object == "":
		s.bucketOp(q)
	default:
		s.objectOp(q)
	}
}

func hostName(host string) string {
	if i := strings.LastIndex(host, ":"); i >= 0 && !strings.Contains(host[i:], "]") {
		return host[:i]
	}
	return host
}

func looksLikeIP(host string) bool {
	return strings.Trim(host, "0123456789.") == "" || strings.HasPrefix(host, "[")
}

// Unsupported subresources: 501 with a standard body.
var bucketUnsupported = []string{"accelerate", "acl", "analytics", "cors", "encryption", "intelligent-tiering",
	"inventory", "lifecycle", "logging", "metrics", "notification", "object-lock", "ownershipControls", "policy",
	"policyStatus", "publicAccessBlock", "replication", "requestPayment", "tagging", "uploads", "versions", "website"}

var objectUnsupported = []string{"acl", "attributes", "legal-hold", "restore", "retention", "select", "tagging", "torrent"}

func unsupported(r *http.Request, names []string) string {
	query := r.URL.Query()
	for _, n := range names {
		if _, ok := query[n]; ok {
			return n
		}
	}
	return ""
}

func (s *Server) bucketOp(q *request) {
	r := q.r
	query := r.URL.Query()
	if sub := unsupported(r, bucketUnsupported); sub != "" {
		q.fail(apiErr("NotImplemented", "The %s subresource is not supported by this store.", sub).on(q.bucket, ""))
		return
	}
	_, versioning := query["versioning"]
	switch r.Method {
	case http.MethodPut:
		if versioning {
			q.fail(apiErr("NotImplemented", "Versioning is not supported: buckets are unversioned.").on(q.bucket, ""))
			return
		}
		s.createBucket(q)
	case http.MethodDelete:
		s.deleteBucket(q)
	case http.MethodHead:
		s.headBucket(q)
	case http.MethodPost:
		if _, ok := query["delete"]; ok {
			s.deleteObjects(q)
			return
		}
		q.fail(apiErr("NotImplemented").on(q.bucket, ""))
	case http.MethodGet:
		switch {
		case versioning:
			s.getBucketVersioning(q)
		case query.Has("location"):
			s.getBucketLocation(q)
		case query.Get("list-type") == "2":
			s.listObjectsV2(q)
		default:
			q.fail(apiErr("NotImplemented", "ListObjects (v1) is not supported; use ListObjectsV2 (list-type=2).").on(q.bucket, ""))
		}
	default:
		q.fail(apiErr("MethodNotAllowed"))
	}
}

func (s *Server) objectOp(q *request) {
	r := q.r
	query := r.URL.Query()
	if len(q.object) > 1024 {
		q.fail(apiErr("KeyTooLongError").on(q.bucket, ""))
		return
	}
	if sub := unsupported(r, objectUnsupported); sub != "" {
		q.fail(apiErr("NotImplemented", "The %s subresource is not supported by this store.", sub).on(q.bucket, q.object))
		return
	}
	if v := query.Get("versionId"); query.Has("versionId") && v != "null" {
		q.fail(apiErr("NotImplemented", "Buckets are unversioned; only versionId=null is accepted.").on(q.bucket, q.object))
		return
	}
	uploadID, hasUpload := query["uploadId"]
	switch r.Method {
	case http.MethodPut:
		switch {
		case hasUpload && r.Header.Get("X-Amz-Copy-Source") != "":
			q.fail(apiErr("NotImplemented", "UploadPartCopy is not supported.").on(q.bucket, q.object))
		case hasUpload:
			s.uploadPart(q, uploadID[0])
		case r.Header.Get("X-Amz-Copy-Source") != "":
			s.copyObject(q)
		default:
			s.putObject(q)
		}
	case http.MethodGet, http.MethodHead:
		if hasUpload {
			q.fail(apiErr("NotImplemented", "ListParts is not supported.").on(q.bucket, q.object))
			return
		}
		if query.Has("partNumber") {
			q.fail(apiErr("NotImplemented", "GetObject by part number is not supported.").on(q.bucket, q.object))
			return
		}
		s.getObject(q, r.Method == http.MethodHead)
	case http.MethodPost:
		switch {
		case query.Has("uploads"):
			s.createMultipart(q)
		case hasUpload:
			s.completeMultipart(q, uploadID[0])
		default:
			q.fail(apiErr("NotImplemented").on(q.bucket, q.object))
		}
	case http.MethodDelete:
		if hasUpload {
			s.abortMultipart(q, uploadID[0])
			return
		}
		s.deleteObject(q)
	default:
		q.fail(apiErr("MethodNotAllowed"))
	}
}

// bucketNames returns the bucket names in order; the caller holds s.mu.
func (s *Server) bucketNames() []string {
	names := make([]string, 0, len(s.buckets))
	for n := range s.buckets {
		names = append(names, n)
	}
	sort.Strings(names)
	return names
}
