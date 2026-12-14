package s3api

import (
	"encoding/hex"
	"encoding/xml"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"sort"
	"strconv"
	"strings"
	"time"

	"odyssey/blobstore/internal/checksum"
	"odyssey/blobstore/internal/index"
)

const defaultContentType = "binary/octet-stream"

// userMeta collects x-amz-meta-* headers (names lower-cased, without the prefix).
func userMeta(h http.Header) map[string]string {
	var meta map[string]string
	for name, values := range h {
		if rest, ok := strings.CutPrefix(strings.ToLower(name), "x-amz-meta-"); ok && rest != "" {
			if meta == nil {
				meta = map[string]string{}
			}
			meta[rest] = strings.Join(values, ",")
		}
	}
	return meta
}

func contentType(h http.Header) string {
	if ct := h.Get("Content-Type"); ct != "" {
		return ct
	}
	return defaultContentType
}

// writeConditions checks If-None-Match: * and If-Match: <etag> on a write against the current
// entry (nil if the key is absent). The caller holds s.mu.
func writeConditions(h http.Header, cur *index.Entry) *APIError {
	if v := h.Get("If-None-Match"); v != "" && cur != nil {
		return apiErr("PreconditionFailed", "At least one of the pre-conditions you specified did not hold: If-None-Match.")
	}
	if v := h.Get("If-Match"); v != "" {
		if cur == nil {
			return apiErr("NoSuchKey")
		}
		if !etagMatches(v, cur.ETag) {
			return apiErr("PreconditionFailed", "At least one of the pre-conditions you specified did not hold: If-Match.")
		}
	}
	return nil
}

func checkWriteConditionHeaders(h http.Header) *APIError {
	if v := h.Get("If-None-Match"); v != "" && strings.TrimSpace(v) != "*" {
		return apiErr("NotImplemented", "If-None-Match on a write only supports '*'.")
	}
	return nil
}

// etagMatches implements an If-Match / If-None-Match list against an ETag.
func etagMatches(list, etag string) bool {
	for _, item := range strings.Split(list, ",") {
		item = strings.TrimSpace(item)
		item = strings.TrimPrefix(item, "W/")
		if item == "*" || strings.Trim(item, `"`) == etag {
			return true
		}
	}
	return false
}

// readConditions evaluates RFC 7232 preconditions in order. It returns 0, 304 or 412.
func readConditions(h http.Header, prefix string, e *index.Entry) int {
	lm := e.LastModified.Truncate(time.Second)
	if v := h.Get(prefix + "If-Match"); v != "" {
		if !etagMatches(v, e.ETag) {
			return http.StatusPreconditionFailed
		}
	} else if t, err := http.ParseTime(h.Get(prefix + "If-Unmodified-Since")); err == nil && lm.After(t) {
		return http.StatusPreconditionFailed
	}
	if v := h.Get(prefix + "If-None-Match"); v != "" {
		if etagMatches(v, e.ETag) {
			return http.StatusNotModified
		}
	} else if t, err := http.ParseTime(h.Get(prefix + "If-Modified-Since")); err == nil && !lm.After(t) {
		return http.StatusNotModified
	}
	return 0
}

func (s *Server) putObject(q *request) {
	if !q.can("write", q.bucket) {
		q.fail(apiErr("AccessDenied").on(q.bucket, q.object))
		return
	}
	if e := checkWriteConditionHeaders(q.r.Header); e != nil {
		q.fail(e.on(q.bucket, q.object))
		return
	}
	if !s.bucketExists(q.bucket) {
		q.fail(apiErr("NoSuchBucket").on(q.bucket, ""))
		return
	}
	rc, e := s.receive(q, "")
	if e != nil {
		q.fail(e.on(q.bucket, q.object))
		return
	}
	defer rc.discard()
	entry := &index.Entry{Size: rc.size, ETag: hex.EncodeToString(rc.md5), MD5: hex.EncodeToString(rc.md5), SHA256: rc.sha256,
		ContentType: contentType(q.r.Header), Meta: userMeta(q.r.Header), Checksums: nonEmpty(rc.sums)}
	if e := s.commit(q, q.bucket, q.object, entry, rc, "put", ""); e != nil {
		q.fail(e.on(q.bucket, q.object))
		return
	}
	h := q.w.Header()
	h.Set("ETag", `"`+entry.ETag+`"`)
	for alg, v := range entry.Checksums {
		h.Set(checksum.Header(alg), v)
	}
	h.Set("Content-Length", "0")
	q.w.WriteHeader(http.StatusOK)
}

func nonEmpty(m map[string]string) map[string]string {
	if len(m) == 0 {
		return nil
	}
	return m
}

// commit puts a new entry into the index under the store-wide lock: the write conditions are
// checked against the current entry, the body becomes a content file, the clock ticks.
func (s *Server) commit(q *request, bucket, key string, entry *index.Entry, rc *received, op, source string) *APIError {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.commitLocked(q, bucket, key, entry, rc, op, source)
}

func (s *Server) commitLocked(q *request, bucket, key string, entry *index.Entry, rc *received, op, source string) *APIError {
	if q.gen != s.gen {
		return apiErr("ServiceUnavailable", "The store was reset during this request.")
	}
	b := s.buckets[bucket]
	if b == nil {
		return apiErr("NoSuchBucket").on(bucket, "")
	}
	if e := writeConditions(q.r.Header, b.Get(key)); e != nil {
		return e
	}
	if rc != nil {
		live, err := s.finalize(rc)
		if err != nil {
			s.logf("finalize %s/%s: %v", bucket, key, err)
			return apiErr("InternalError")
		}
		entry.Live = live
	}
	seq, at := s.tick()
	entry.LastModified = s.writeTime(q, at)
	old := b.Put(key, entry)
	s.ref(entry)
	s.unref(old)
	s.record(q, seq, at, op, bucket, key, entry, source)
	return nil
}

// writeTime is the logical time, or in generator mode the x-blob-time the generator gives.
func (s *Server) writeTime(q *request, at time.Time) time.Time {
	if s.cfg.Generator {
		if v := q.r.Header.Get("X-Blob-Time"); v != "" {
			if t, err := index.ParseTime(v); err == nil {
				return t
			}
		}
	}
	return at
}

func (s *Server) bucketExists(name string) bool {
	s.mu.RLock()
	defer s.mu.RUnlock()
	return s.buckets[name] != nil
}

func setObjectHeaders(h http.Header, e *index.Entry) {
	h.Set("Content-Type", e.ContentType)
	h.Set("ETag", `"`+e.ETag+`"`)
	h.Set("Last-Modified", e.LastModified.UTC().Format(http.TimeFormat))
	h.Set("Accept-Ranges", "bytes")
	names := make([]string, 0, len(e.Meta))
	for k := range e.Meta {
		names = append(names, k)
	}
	sort.Strings(names)
	for _, k := range names {
		h["X-Amz-Meta-"+k] = []string{e.Meta[k]}
	}
}

// parseRange reads one byte range. ok=false means serve the whole object (no Range, several
// ranges, or a malformed header); unsatisfiable means 416.
func parseRange(v string, size int64) (start, length int64, ok, unsatisfiable bool) {
	spec, found := strings.CutPrefix(strings.TrimSpace(v), "bytes=")
	if !found || strings.Contains(spec, ",") {
		return 0, size, false, false
	}
	first, last, found := strings.Cut(strings.TrimSpace(spec), "-")
	if !found {
		return 0, size, false, false
	}
	if first == "" {
		n, err := strconv.ParseInt(last, 10, 64)
		if err != nil || n < 0 {
			return 0, size, false, false
		}
		if n == 0 || size == 0 {
			return 0, 0, false, true
		}
		if n > size {
			n = size
		}
		return size - n, n, true, false
	}
	a, err := strconv.ParseInt(first, 10, 64)
	if err != nil || a < 0 {
		return 0, size, false, false
	}
	end := size - 1
	if last != "" {
		b, err := strconv.ParseInt(last, 10, 64)
		if err != nil || b < a {
			return 0, size, false, false
		}
		if b < end {
			end = b
		}
	}
	if a >= size {
		return 0, 0, false, true
	}
	return a, end - a + 1, true, false
}

func (s *Server) getObject(q *request, head bool) {
	if !q.can("read", q.bucket) {
		q.fail(apiErr("AccessDenied").on(q.bucket, q.object))
		return
	}
	s.mu.RLock()
	b := s.buckets[q.bucket]
	if b == nil {
		s.mu.RUnlock()
		q.fail(apiErr("NoSuchBucket").on(q.bucket, ""))
		return
	}
	e := b.Get(q.object)
	if e == nil {
		s.mu.RUnlock()
		q.fail(apiErr("NoSuchKey").on(q.bucket, q.object))
		return
	}
	f, err := os.Open(s.contentPath(e))
	s.mu.RUnlock()
	if err != nil {
		s.logf("open %s: %v", s.contentPath(e), err)
		q.fail(apiErr("InternalError"))
		return
	}
	defer f.Close()
	h := q.w.Header()
	switch readConditions(q.r.Header, "", e) {
	case http.StatusPreconditionFailed:
		q.fail(apiErr("PreconditionFailed").on(q.bucket, q.object))
		return
	case http.StatusNotModified:
		h.Set("ETag", `"`+e.ETag+`"`)
		h.Set("Last-Modified", e.LastModified.UTC().Format(http.TimeFormat))
		q.w.WriteHeader(http.StatusNotModified)
		return
	}
	start, length, partial, bad := parseRange(q.r.Header.Get("Range"), e.Size)
	if bad {
		q.fail(apiErr("InvalidRange").on(q.bucket, q.object))
		return
	}
	setObjectHeaders(h, e)
	status := http.StatusOK
	if partial {
		h.Set("Content-Range", fmt.Sprintf("bytes %d-%d/%d", start, start+length-1, e.Size))
		status = http.StatusPartialContent
	} else if strings.EqualFold(q.r.Header.Get("X-Amz-Checksum-Mode"), "ENABLED") {
		for _, alg := range checksum.Algorithms {
			if v, ok := e.Checksums[alg]; ok {
				h.Set(checksum.Header(alg), v)
				if strings.Contains(v, "-") {
					h.Set("X-Amz-Checksum-Type", "COMPOSITE")
				} else {
					h.Set("X-Amz-Checksum-Type", "FULL_OBJECT")
				}
			}
		}
	}
	h.Set("Content-Length", strconv.FormatInt(length, 10))
	q.w.WriteHeader(status)
	if head || length == 0 {
		return
	}
	if start > 0 {
		if _, err := f.Seek(start, io.SeekStart); err != nil {
			return
		}
	}
	io.CopyN(q.w, f, length)
}

func (s *Server) deleteObject(q *request) {
	if !q.can("delete", q.bucket) {
		q.fail(apiErr("AccessDenied").on(q.bucket, q.object))
		return
	}
	s.mu.Lock()
	b := s.buckets[q.bucket]
	if b == nil {
		s.mu.Unlock()
		q.fail(apiErr("NoSuchBucket").on(q.bucket, ""))
		return
	}
	if e := writeConditions(http.Header{"If-Match": q.r.Header.Values("If-Match")}, b.Get(q.object)); e != nil {
		s.mu.Unlock()
		q.fail(e.on(q.bucket, q.object))
		return
	}
	old := b.Delete(q.object)
	seq, at := s.tick()
	s.unref(old)
	s.record(q, seq, at, "delete", q.bucket, q.object, old, "")
	s.mu.Unlock()
	q.w.WriteHeader(http.StatusNoContent)
}

type deleteRequest struct {
	XMLName xml.Name `xml:"Delete"`
	Quiet   bool     `xml:"Quiet"`
	Objects []struct {
		Key       string `xml:"Key"`
		VersionID string `xml:"VersionId"`
	} `xml:"Object"`
}

type deleteResult struct {
	XMLName xml.Name        `xml:"http://s3.amazonaws.com/doc/2006-03-01/ DeleteResult"`
	Deleted []deletedObject `xml:"Deleted"`
	Errors  []deleteError   `xml:"Error"`
}

type deletedObject struct {
	Key string `xml:"Key"`
}

type deleteError struct {
	Key     string `xml:"Key"`
	Code    string `xml:"Code"`
	Message string `xml:"Message"`
}

func (s *Server) deleteObjects(q *request) {
	if !q.can("delete", q.bucket) {
		q.fail(apiErr("AccessDenied").on(q.bucket, ""))
		return
	}
	hasDigest := q.r.Header.Get("Content-Md5") != ""
	for name := range q.r.Header {
		if _, ok := checksum.FromHeader(name); ok {
			hasDigest = true
		}
	}
	if q.r.Header.Get("X-Amz-Trailer") != "" {
		hasDigest = true
	}
	if !hasDigest {
		q.fail(apiErr("InvalidRequest", "Missing required header for this request: Content-MD5 or x-amz-checksum-*.").on(q.bucket, ""))
		return
	}
	rc, e := s.receive(q, "")
	if e != nil {
		q.fail(e.on(q.bucket, ""))
		return
	}
	data, err := os.ReadFile(rc.tmp)
	rc.discard()
	if err != nil {
		q.fail(apiErr("InternalError"))
		return
	}
	var req deleteRequest
	if err := xml.Unmarshal(data, &req); err != nil || len(req.Objects) == 0 || len(req.Objects) > 1000 {
		q.fail(apiErr("MalformedXML").on(q.bucket, ""))
		return
	}
	var res deleteResult
	s.mu.Lock()
	if q.gen != s.gen {
		s.mu.Unlock()
		q.fail(apiErr("ServiceUnavailable", "The store was reset during this request."))
		return
	}
	b := s.buckets[q.bucket]
	if b == nil {
		s.mu.Unlock()
		q.fail(apiErr("NoSuchBucket").on(q.bucket, ""))
		return
	}
	for _, o := range req.Objects {
		switch {
		case o.VersionID != "" && o.VersionID != "null":
			res.Errors = append(res.Errors, deleteError{o.Key, "NotImplemented", "Buckets are unversioned."})
		case o.Key == "" || len(o.Key) > 1024:
			res.Errors = append(res.Errors, deleteError{o.Key, "InvalidArgument", "Invalid key."})
		default:
			old := b.Delete(o.Key)
			seq, at := s.tick()
			s.unref(old)
			s.record(q, seq, at, "delete", q.bucket, o.Key, old, "")
			if !req.Quiet {
				res.Deleted = append(res.Deleted, deletedObject{o.Key})
			}
		}
	}
	s.mu.Unlock()
	q.writeXML(http.StatusOK, res)
}

type copyResult struct {
	XMLName      xml.Name `xml:"http://s3.amazonaws.com/doc/2006-03-01/ CopyObjectResult"`
	LastModified string   `xml:"LastModified"`
	ETag         string   `xml:"ETag"`
}

func (s *Server) copyObject(q *request) {
	raw := q.r.Header.Get("X-Amz-Copy-Source")
	src, err := url.PathUnescape(raw)
	if err != nil {
		q.fail(apiErr("InvalidArgument", "x-amz-copy-source is not URL-encoded.").on(q.bucket, q.object))
		return
	}
	src, version, _ := strings.Cut(src, "?")
	if version != "" && version != "versionId=null" {
		q.fail(apiErr("NotImplemented", "Buckets are unversioned; copy without a versionId.").on(q.bucket, q.object))
		return
	}
	srcBucket, srcKey, _ := strings.Cut(strings.TrimPrefix(src, "/"), "/")
	if srcBucket == "" || srcKey == "" {
		q.fail(apiErr("InvalidArgument", "x-amz-copy-source must be bucket/key.").on(q.bucket, q.object))
		return
	}
	if !q.can("read", srcBucket) || !q.can("write", q.bucket) {
		q.fail(apiErr("AccessDenied").on(q.bucket, q.object))
		return
	}
	directive := q.r.Header.Get("X-Amz-Metadata-Directive")
	if directive == "" {
		directive = "COPY"
	}
	if directive != "COPY" && directive != "REPLACE" {
		q.fail(apiErr("InvalidArgument", "Unknown metadata directive.").on(q.bucket, q.object))
		return
	}
	if e := checkWriteConditionHeaders(q.r.Header); e != nil {
		q.fail(e.on(q.bucket, q.object))
		return
	}
	// A copy may carry an (empty) body; read it so the payload signature is checked.
	if _, e := q.readSmallBody(0); e != nil {
		q.fail(e.on(q.bucket, q.object))
		return
	}
	// The source is read and the destination written under one hold of the store-wide lock.
	s.mu.Lock()
	defer s.mu.Unlock()
	if q.gen != s.gen {
		q.fail(apiErr("ServiceUnavailable", "The store was reset during this request."))
		return
	}
	sb := s.buckets[srcBucket]
	var se *index.Entry
	if sb != nil {
		se = sb.Get(srcKey)
	}
	var fail *APIError
	switch {
	case sb == nil:
		fail = apiErr("NoSuchBucket").on(srcBucket, "")
	case se == nil:
		fail = apiErr("NoSuchKey").on(srcBucket, srcKey)
	case readConditions(q.r.Header, "X-Amz-Copy-Source-", se) != 0:
		fail = apiErr("PreconditionFailed").on(srcBucket, srcKey)
	case srcBucket == q.bucket && srcKey == q.object && directive == "COPY":
		fail = apiErr("InvalidRequest", "This copy request is illegal because it is trying to copy an object to itself without changing the object's metadata.").on(q.bucket, q.object)
	}
	if fail != nil {
		q.fail(fail)
		return
	}
	entry := &index.Entry{Size: se.Size, ETag: se.MD5, MD5: se.MD5, SHA256: se.SHA256, Live: se.Live,
		ContentType: se.ContentType, Meta: se.Meta}
	for alg, v := range se.Checksums {
		if !strings.Contains(v, "-") {
			if entry.Checksums == nil {
				entry.Checksums = map[string]string{}
			}
			entry.Checksums[alg] = v
		}
	}
	if directive == "REPLACE" {
		entry.ContentType, entry.Meta = contentType(q.r.Header), userMeta(q.r.Header)
	}
	if e := s.commitLocked(q, q.bucket, q.object, entry, nil, "copy", srcBucket+"/"+srcKey); e != nil {
		q.fail(e.on(q.bucket, q.object))
		return
	}
	q.writeXML(http.StatusOK, copyResult{LastModified: index.FormatTime(entry.LastModified), ETag: `"` + entry.ETag + `"`})
}
