package s3api

import (
	"crypto/md5"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"hash"
	"io"
	"os"
	"path/filepath"
	"strings"
	"sync"

	"odyssey/blobstore/internal/checksum"
	"odyssey/blobstore/internal/chunked"
)

// reserveBytes of the data file system are never budgeted (directories, the keys file's
// neighbours, rounding), so the store meets StorageFull before ENOSPC.
const reserveBytes = 4 << 20

const pageSize = 4096

// pages is what a file of n bytes takes on tmpfs (whole pages, at least one).
func pages(n int64) int64 {
	if n <= 0 {
		return pageSize
	}
	return (n + pageSize - 1) / pageSize * pageSize
}

var errBudget = errors.New("write budget exceeded")

// account is the write budget of one generation of the data directory.
type account struct {
	mu     sync.Mutex
	used   int64
	budget int64
}

func (a *account) reserve(n int64) bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.used+n > a.budget {
		return false
	}
	a.used += n
	return true
}

func (a *account) release(n int64) {
	a.mu.Lock()
	a.used -= n
	a.mu.Unlock()
}

// Used is the budgeted bytes in use.
func (a *account) Used() int64 {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.used
}

// budgetWriter reserves as it goes, for a body of unknown length.
type budgetWriter struct {
	w        io.Writer
	acct     *account
	reserved *int64
	written  int64
}

func (b *budgetWriter) Write(p []byte) (int, error) {
	need := pages(b.written+int64(len(p))) - *b.reserved
	if need > 0 {
		if !b.acct.reserve(need) {
			return 0, errBudget
		}
		*b.reserved += need
	}
	n, err := b.w.Write(p)
	b.written += int64(n)
	return n, err
}

// received is a request body on the data directory, not yet part of the index.
type received struct {
	tmp      string
	size     int64
	md5      []byte
	sha256   string
	sums     map[string]string // algorithm -> wire value, for every algorithm asked for
	reserved int64
	acct     *account
}

func (rc *received) discard() {
	if rc == nil || rc.tmp == "" {
		return
	}
	os.Remove(rc.tmp)
	rc.acct.release(rc.reserved)
	rc.tmp = ""
}

// checksumAlgorithms are the algorithms a body must be hashed with: every x-amz-checksum-*
// header, the trailer's and the SDK's declared algorithm, plus extra.
func checksumAlgorithms(q *request, extra string) ([]string, *APIError) {
	set := map[string]bool{}
	if extra != "" {
		set[extra] = true
	}
	for name := range q.r.Header {
		if alg, ok := checksum.FromHeader(name); ok {
			set[alg] = true
		} else if strings.HasPrefix(strings.ToLower(name), "x-amz-checksum-") && strings.ToLower(name) != "x-amz-checksum-mode" &&
			strings.ToLower(name) != "x-amz-checksum-algorithm" && strings.ToLower(name) != "x-amz-checksum-type" {
			return nil, apiErr("InvalidRequest", "Unknown checksum header %s.", name)
		}
	}
	for _, t := range strings.Split(q.r.Header.Get("X-Amz-Trailer"), ",") {
		if t = strings.TrimSpace(t); t == "" {
			continue
		}
		alg, ok := checksum.FromHeader(t)
		if !ok {
			return nil, apiErr("InvalidRequest", "Unsupported trailer %s.", t)
		}
		set[alg] = true
	}
	if v := q.r.Header.Get("X-Amz-Sdk-Checksum-Algorithm"); v != "" {
		alg, ok := checksum.Known(v)
		if !ok {
			return nil, apiErr("InvalidRequest", "Unsupported checksum algorithm %s.", v)
		}
		set[alg] = true
	}
	var out []string
	for _, a := range checksum.Algorithms {
		if set[a] {
			out = append(out, a)
		}
	}
	return out, nil
}

// receive writes the request body to a temporary file on the data directory, hashing it, and
// verifies the payload signature, Content-MD5 and every checksum (header or trailer).
func (s *Server) receive(q *request, extraAlg string) (*received, *APIError) {
	algs, e := checksumAlgorithms(q, extraAlg)
	if e != nil {
		return nil, e
	}
	src, chunks, length, e := q.body()
	if e != nil {
		return nil, e
	}
	if length < 0 {
		return nil, apiErr("MissingContentLength")
	}
	rc := &received{acct: q.acct, sums: map[string]string{}}
	if !q.acct.reserve(pages(length)) {
		return nil, apiErr("StorageFull")
	}
	rc.reserved = pages(length)
	f, err := os.CreateTemp(filepath.Join(s.cfg.DataDir, "tmp"), "put-")
	if err != nil {
		q.acct.release(rc.reserved)
		return nil, apiErr("InternalError")
	}
	rc.tmp = f.Name()
	hm, hs := md5.New(), sha256.New()
	writers := []io.Writer{f, hm, hs}
	hashes := map[string]hash.Hash{}
	for _, a := range algs {
		hashes[a] = checksum.New(a)
		writers = append(writers, hashes[a])
	}
	var dst io.Writer = io.MultiWriter(writers...)
	dst = &budgetWriter{w: dst, acct: q.acct, reserved: &rc.reserved}
	n, err := copyBuffered(dst, io.LimitReader(src, length+1))
	if cerr := f.Close(); err == nil && cerr != nil {
		err = cerr
	}
	if err == nil && n == length {
		// Drain to the end so the last chunk signature, the trailer and the payload hash are checked.
		var extra int64
		extra, err = copyBuffered(io.Discard, src)
		n += extra
	}
	if err != nil {
		rc.discard()
		return nil, bodyError(err)
	}
	if n != length {
		rc.discard()
		return nil, apiErr("IncompleteBody")
	}
	rc.size, rc.md5, rc.sha256 = n, hm.Sum(nil), hex.EncodeToString(hs.Sum(nil))
	for a, h := range hashes {
		rc.sums[a] = checksum.Encode(h.Sum(nil))
	}
	if e := verifyDigests(q, rc, chunks); e != nil {
		rc.discard()
		return nil, e
	}
	return rc, nil
}

// verifyDigests checks Content-MD5 and each checksum given in a header or the trailer.
func verifyDigests(q *request, rc *received, chunks *chunked.Reader) *APIError {
	if v := q.r.Header.Get("Content-Md5"); v != "" {
		want, err := base64.StdEncoding.DecodeString(v)
		if err != nil || len(want) != md5.Size {
			return apiErr("InvalidDigest")
		}
		if string(want) != string(rc.md5) {
			return apiErr("BadDigest", "The Content-MD5 you specified did not match what was received.")
		}
	}
	given := map[string]string{}
	for name, values := range q.r.Header {
		if alg, ok := checksum.FromHeader(name); ok && len(values) > 0 {
			given[alg] = values[0]
		}
	}
	if chunks != nil {
		for name, v := range chunks.Trailers {
			if alg, ok := checksum.FromHeader(name); ok {
				given[alg] = v
			}
		}
	}
	for _, t := range strings.Split(q.r.Header.Get("X-Amz-Trailer"), ",") {
		if alg, ok := checksum.FromHeader(strings.TrimSpace(t)); ok {
			if _, present := given[alg]; !present {
				return apiErr("InvalidRequest", "The trailer %s was declared but not sent.", t)
			}
		}
	}
	for alg, v := range given {
		if rc.sums[alg] != v {
			return apiErr("BadDigest", "The %s you specified did not match the calculated checksum.", alg)
		}
	}
	// Keep only the checksums the client gave: those are the object's.
	for alg := range rc.sums {
		if _, ok := given[alg]; !ok {
			delete(rc.sums, alg)
		}
	}
	return nil
}

// finalize moves a received body to its content file (or drops it if the content is already
// on the seed or the data directory); live reports which. The caller holds s.mu.
func (s *Server) finalize(rc *received) (live bool, err error) {
	if s.seedSHA[rc.sha256] {
		rc.discard()
		return false, nil
	}
	path := s.livePath(rc.sha256)
	if s.refs[rc.sha256] > 0 {
		rc.discard()
		return true, nil
	}
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return false, err
	}
	if err := os.Rename(rc.tmp, path); err != nil {
		return false, err
	}
	// The content file keeps its pages from the reservation; return any excess.
	if excess := rc.reserved - pages(rc.size); excess > 0 {
		rc.acct.release(excess)
	}
	rc.tmp = ""
	return true, nil
}

// copyBuffers are reused by every body copy (one 64 KiB buffer per request in flight).
var copyBuffers = sync.Pool{New: func() any { b := make([]byte, 64<<10); return &b }}

func copyBuffered(dst io.Writer, src io.Reader) (int64, error) {
	buf := copyBuffers.Get().(*[]byte)
	defer copyBuffers.Put(buf)
	return io.CopyBuffer(dst, src, *buf)
}

// fsSize is the data file system's size in bytes.
func fsSize(dir string) (int64, error) {
	return statfsSize(dir)
}
