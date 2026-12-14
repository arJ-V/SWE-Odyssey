package s3api

import (
	"encoding/json"
	"fmt"
	"math"
	"net/http"
	"strconv"
	"time"

	"odyssey/blobstore/internal/index"
	"odyssey/blobstore/internal/seed"
)

// house answers the extensions under /_blob/.
func (s *Server) house(q *request, path string) {
	r := q.r
	switch {
	case path == "ready" && (r.Method == http.MethodGet || r.Method == http.MethodHead):
		if !s.ready.Load() {
			q.writeJSON(http.StatusServiceUnavailable, map[string]bool{"ready": false})
			return
		}
		q.writeJSON(http.StatusOK, map[string]bool{"ready": true})
	case path == "usage" && r.Method == http.MethodGet:
		q.writeJSON(http.StatusOK, s.usage())
	case path == "digest" && r.Method == http.MethodGet:
		if !s.houseAuth(q, "journal") {
			return
		}
		s.mu.RLock()
		d := s.digestLocked()
		s.mu.RUnlock()
		q.writeJSON(http.StatusOK, map[string]any{"digest": d, "seed_digest": s.seedDigest, "at_seed": d == s.seedDigest})
	case path == "journal" && r.Method == http.MethodGet:
		if !s.houseAuth(q, "journal") {
			return
		}
		since, _ := strconv.ParseInt(r.URL.Query().Get("since"), 10, 64)
		s.mu.RLock()
		out := []JournalEntry{}
		for _, j := range s.journal {
			if j.seq > since {
				out = append(out, j.entry())
			}
		}
		last := s.mutations
		s.mu.RUnlock()
		q.writeJSON(http.StatusOK, map[string]any{"entries": out, "last": last})
	case path == "admin/snapshot" && r.Method == http.MethodPost:
		if !s.cfg.Generator {
			q.fail(apiErr("NotImplemented", "Snapshots are taken in generator mode only."))
			return
		}
		if !s.houseAuth(q, "admin") {
			return
		}
		s.snapshot(q)
	default:
		q.fail(apiErr("MethodNotAllowed", "Unknown house endpoint /_blob/%s.", path))
	}
}

func (s *Server) houseAuth(q *request, grant string) bool {
	if !s.ready.Load() {
		q.fail(apiErr("ServiceUnavailable"))
		return false
	}
	if e := s.authenticate(q); e != nil {
		q.fail(e)
		return false
	}
	if (grant == "admin" && !q.admin) || (grant == "journal" && !q.can("journal", "")) {
		q.fail(apiErr("AccessDenied"))
		return false
	}
	return true
}

func (q *request) writeJSON(status int, v any) {
	out, _ := json.Marshal(v)
	out = append(out, '\n')
	h := q.w.Header()
	h.Set("Content-Type", "application/json")
	h.Set("Content-Length", fmt.Sprint(len(out)))
	q.w.WriteHeader(status)
	if q.r.Method != http.MethodHead {
		q.w.Write(out)
	}
}

// Usage is GET /_blob/usage.
type Usage struct {
	CapacityBytes int64         `json:"capacity_bytes"`
	UsedBytes     int64         `json:"used_bytes"`
	Percent       float64       `json:"percent"`
	Buckets       []BucketUsage `json:"buckets"`
}

// BucketUsage is one bucket's line; clones are listed, not counted.
type BucketUsage struct {
	Name    string  `json:"name"`
	Objects int     `json:"objects"`
	Bytes   int64   `json:"bytes"`
	CloneOf *string `json:"clone_of"`
}

func (s *Server) usage() Usage {
	u := Usage{CapacityBytes: s.capacity, Buckets: []BucketUsage{}}
	s.mu.RLock()
	for _, n := range s.bucketNames() {
		b := s.buckets[n]
		line := BucketUsage{Name: n, Objects: b.Len(), Bytes: b.Bytes()}
		if b.CloneOf != "" {
			base := b.CloneOf
			line.CloneOf = &base
		} else {
			u.UsedBytes += b.Bytes()
		}
		u.Buckets = append(u.Buckets, line)
	}
	s.mu.RUnlock()
	if u.CapacityBytes > 0 {
		u.Percent = math.Round(float64(u.UsedBytes)*10000/float64(u.CapacityBytes)) / 100
	}
	return u
}

type snapshotRequest struct {
	Dir           string     `json:"dir"`
	Epoch         string     `json:"epoch"`
	CapacityBytes int64      `json:"capacity_bytes"`
	Keys          []seed.Key `json:"keys"`
}

// snapshot writes the current state as a canonical seed directory (generator mode).
func (s *Server) snapshot(q *request) {
	raw, e := q.readSmallBody(1 << 20)
	if e != nil {
		q.fail(e)
		return
	}
	var req snapshotRequest
	if err := json.Unmarshal(raw, &req); err != nil || req.Dir == "" {
		q.fail(apiErr("InvalidArgument", "The body must be JSON with dir, epoch, capacity_bytes and keys."))
		return
	}
	epoch := s.epoch
	if req.Epoch != "" {
		t, err := index.ParseTime(req.Epoch)
		if err != nil {
			q.fail(apiErr("InvalidArgument", "epoch: %s", err.Error()))
			return
		}
		epoch = t
	}
	capacity := req.CapacityBytes
	if capacity == 0 {
		capacity = s.capacity
	}
	if err := seed.ValidateKeys(req.Keys); err != nil {
		q.fail(apiErr("InvalidArgument", "keys: %s", err.Error()))
		return
	}
	s.mu.RLock()
	defer s.mu.RUnlock()
	st := &seed.Store{Format: seed.Format, Epoch: index.FormatTime(epoch), CapacityBytes: capacity,
		Keys: req.Keys, Buckets: []seed.BucketRec{}}
	if st.Keys == nil {
		st.Keys = []seed.Key{}
	}
	var objects []seed.Object
	paths := map[string]string{}
	var list []*index.Bucket
	for _, n := range s.bucketNames() {
		b := s.buckets[n]
		if b.CloneOf != "" {
			q.fail(apiErr("InvalidRequest", "Delete the clone bucket %s before a snapshot.", n))
			return
		}
		list = append(list, b)
		st.Buckets = append(st.Buckets, seed.BucketRec{Name: n, Created: index.FormatTime(b.Created)})
		for _, k := range b.Keys() {
			en := b.Get(k)
			objects = append(objects, seed.Object{Bucket: n, Key: k, Size: en.Size, ETag: en.ETag, MD5: en.MD5,
				SHA256: en.SHA256, ContentType: en.ContentType, Meta: en.Meta, Checksums: en.Checksums,
				LastModified: index.FormatTime(en.LastModified)})
			paths[en.SHA256] = s.contentPath(en)
			st.Objects++
			st.Bytes += en.Size
		}
	}
	st.Digest = index.Digest(list)
	started := time.Now()
	if err := seed.Write(req.Dir, st, objects, func(o seed.Object) string { return paths[o.SHA256] }); err != nil {
		q.fail(apiErr("InternalError", "snapshot: %s", err.Error()))
		return
	}
	s.logf("snapshot written to %s: %d objects, %d bytes, digest %s (%s)", req.Dir, st.Objects, st.Bytes,
		st.Digest[:16], time.Since(started).Round(time.Millisecond))
	q.writeJSON(http.StatusOK, map[string]any{"dir": req.Dir, "objects": st.Objects, "bytes": st.Bytes, "digest": st.Digest})
}
