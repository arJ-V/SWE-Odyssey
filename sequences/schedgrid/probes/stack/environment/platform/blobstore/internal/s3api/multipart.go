package s3api

import (
	"crypto/md5"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/xml"
	"fmt"
	"hash"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"

	"odyssey/blobstore/internal/checksum"
	"odyssey/blobstore/internal/index"
)

const (
	minPartSize = 5 << 20
	maxParts    = 10000
)

type upload struct {
	id, bucket, key string
	contentType     string
	meta            map[string]string
	alg             string // x-amz-checksum-algorithm of the upload, or ""
	parts           map[int]*part
	completing      bool
}

type part struct {
	path      string
	size      int64
	md5       []byte
	checksums map[string]string
}

func (s *Server) uploadDir(id string) string { return filepath.Join(s.cfg.DataDir, "mpu", id) }

// dropUpload removes an upload and its part files; the caller holds s.mu.
func (s *Server) dropUpload(id string) {
	u := s.uploads[id]
	if u == nil {
		return
	}
	for _, p := range u.parts {
		if os.Remove(p.path) == nil {
			s.acct.release(pages(p.size))
		}
	}
	os.RemoveAll(s.uploadDir(id))
	delete(s.uploads, id)
}

type initiateResult struct {
	XMLName  xml.Name `xml:"http://s3.amazonaws.com/doc/2006-03-01/ InitiateMultipartUploadResult"`
	Bucket   string   `xml:"Bucket"`
	Key      string   `xml:"Key"`
	UploadID string   `xml:"UploadId"`
}

func (s *Server) createMultipart(q *request) {
	if !q.can("write", q.bucket) {
		q.fail(apiErr("AccessDenied").on(q.bucket, q.object))
		return
	}
	alg := ""
	if v := q.r.Header.Get("X-Amz-Checksum-Algorithm"); v != "" {
		a, ok := checksum.Known(v)
		if !ok {
			q.fail(apiErr("InvalidRequest", "Unsupported checksum algorithm %s.", v).on(q.bucket, q.object))
			return
		}
		alg = a
	}
	if _, e := q.readSmallBody(0); e != nil {
		q.fail(e.on(q.bucket, q.object))
		return
	}
	s.mu.Lock()
	if s.buckets[q.bucket] == nil {
		s.mu.Unlock()
		q.fail(apiErr("NoSuchBucket").on(q.bucket, ""))
		return
	}
	s.uploadSeq++
	id := fmt.Sprintf("mpu-%08d", s.uploadSeq)
	s.uploads[id] = &upload{id: id, bucket: q.bucket, key: q.object, contentType: contentType(q.r.Header),
		meta: userMeta(q.r.Header), alg: alg, parts: map[int]*part{}}
	s.mu.Unlock()
	if alg != "" {
		q.w.Header().Set("X-Amz-Checksum-Algorithm", alg)
	}
	q.writeXML(http.StatusOK, initiateResult{Bucket: q.bucket, Key: q.object, UploadID: id})
}

// liveUpload finds an upload for this request's bucket and key; the caller holds s.mu.
func (s *Server) liveUpload(q *request, id string) *upload {
	u := s.uploads[id]
	if u == nil || u.bucket != q.bucket || u.key != q.object || u.completing || q.gen != s.gen {
		return nil
	}
	return u
}

func (s *Server) uploadPart(q *request, id string) {
	if !q.can("write", q.bucket) {
		q.fail(apiErr("AccessDenied").on(q.bucket, q.object))
		return
	}
	n, err := strconv.Atoi(q.r.URL.Query().Get("partNumber"))
	if err != nil || n < 1 || n > maxParts {
		q.fail(apiErr("InvalidArgument", "Part number must be an integer between 1 and 10000, inclusive.").on(q.bucket, q.object))
		return
	}
	s.mu.RLock()
	u := s.liveUpload(q, id)
	alg := ""
	if u != nil {
		alg = u.alg
	}
	s.mu.RUnlock()
	if u == nil {
		q.fail(apiErr("NoSuchUpload").on(q.bucket, q.object))
		return
	}
	rc, e := s.receive(q, alg)
	if e != nil {
		q.fail(e.on(q.bucket, q.object))
		return
	}
	defer rc.discard()
	sums := map[string]string{}
	for a, v := range rc.sums {
		sums[a] = v
	}
	if alg != "" && sums[alg] == "" {
		// receive keeps only the checksums the client sent; the upload's algorithm is always kept.
		f, err := os.Open(rc.tmp)
		if err == nil {
			h := checksum.New(alg)
			io.Copy(h, f)
			f.Close()
			sums[alg] = checksum.Encode(h.Sum(nil))
		}
	}
	s.mu.Lock()
	u = s.liveUpload(q, id)
	if u == nil {
		s.mu.Unlock()
		q.fail(apiErr("NoSuchUpload").on(q.bucket, q.object))
		return
	}
	dir := s.uploadDir(id)
	path := filepath.Join(dir, strconv.Itoa(n))
	if err := os.MkdirAll(dir, 0o700); err == nil {
		err = os.Rename(rc.tmp, path)
	}
	if err != nil {
		s.mu.Unlock()
		s.logf("part %s/%d: %v", id, n, err)
		q.fail(apiErr("InternalError"))
		return
	}
	if old := u.parts[n]; old != nil {
		s.acct.release(pages(old.size)) // the rename replaced its file
	}
	if excess := rc.reserved - pages(rc.size); excess > 0 {
		rc.acct.release(excess)
	}
	rc.tmp = ""
	u.parts[n] = &part{path: path, size: rc.size, md5: rc.md5, checksums: sums}
	s.mu.Unlock()
	h := q.w.Header()
	h.Set("ETag", `"`+hex.EncodeToString(rc.md5)+`"`)
	for a, v := range sums {
		h.Set(checksum.Header(a), v)
	}
	h.Set("Content-Length", "0")
	q.w.WriteHeader(http.StatusOK)
}

type completeRequest struct {
	XMLName xml.Name `xml:"CompleteMultipartUpload"`
	Parts   []struct {
		PartNumber        int    `xml:"PartNumber"`
		ETag              string `xml:"ETag"`
		ChecksumCRC32     string `xml:"ChecksumCRC32"`
		ChecksumCRC32C    string `xml:"ChecksumCRC32C"`
		ChecksumCRC64NVME string `xml:"ChecksumCRC64NVME"`
		ChecksumSHA1      string `xml:"ChecksumSHA1"`
		ChecksumSHA256    string `xml:"ChecksumSHA256"`
	} `xml:"Part"`
}

type completeResult struct {
	XMLName           xml.Name `xml:"http://s3.amazonaws.com/doc/2006-03-01/ CompleteMultipartUploadResult"`
	Location          string   `xml:"Location"`
	Bucket            string   `xml:"Bucket"`
	Key               string   `xml:"Key"`
	ETag              string   `xml:"ETag"`
	ChecksumCRC32     string   `xml:"ChecksumCRC32,omitempty"`
	ChecksumCRC32C    string   `xml:"ChecksumCRC32C,omitempty"`
	ChecksumCRC64NVME string   `xml:"ChecksumCRC64NVME,omitempty"`
	ChecksumSHA1      string   `xml:"ChecksumSHA1,omitempty"`
	ChecksumSHA256    string   `xml:"ChecksumSHA256,omitempty"`
}

func (s *Server) completeMultipart(q *request, id string) {
	if !q.can("write", q.bucket) {
		q.fail(apiErr("AccessDenied").on(q.bucket, q.object))
		return
	}
	if e := checkWriteConditionHeaders(q.r.Header); e != nil {
		q.fail(e.on(q.bucket, q.object))
		return
	}
	body, e := q.readSmallBody(4 << 20)
	if e != nil {
		q.fail(e.on(q.bucket, q.object))
		return
	}
	var req completeRequest
	if err := xml.Unmarshal(body, &req); err != nil || len(req.Parts) == 0 || len(req.Parts) > maxParts {
		q.fail(apiErr("MalformedXML").on(q.bucket, q.object))
		return
	}
	// Check the list and claim the upload.
	s.mu.Lock()
	u := s.liveUpload(q, id)
	if u == nil {
		s.mu.Unlock()
		q.fail(apiErr("NoSuchUpload").on(q.bucket, q.object))
		return
	}
	var parts []*part
	var fail *APIError
	for i := 1; i < len(req.Parts); i++ {
		if req.Parts[i].PartNumber <= req.Parts[i-1].PartNumber {
			fail = apiErr("InvalidPartOrder")
		}
	}
	for i, rp := range req.Parts {
		if fail != nil {
			break
		}
		p := u.parts[rp.PartNumber]
		given := map[string]string{"CRC32": rp.ChecksumCRC32, "CRC32C": rp.ChecksumCRC32C,
			"CRC64NVME": rp.ChecksumCRC64NVME, "SHA1": rp.ChecksumSHA1, "SHA256": rp.ChecksumSHA256}
		switch {
		case p == nil || strings.Trim(strings.TrimSpace(rp.ETag), `"`) != hex.EncodeToString(p.md5):
			fail = apiErr("InvalidPart")
		case i < len(req.Parts)-1 && p.size < minPartSize:
			fail = apiErr("EntityTooSmall", "Your proposed upload is smaller than the minimum allowed object size: part %d has %d bytes, every part but the last needs at least 5 MiB.", rp.PartNumber, p.size)
		}
		if fail == nil {
			for alg, v := range given {
				if v != "" && p.checksums[alg] != "" && p.checksums[alg] != v {
					fail = apiErr("InvalidPart", "The %s checksum of part %d does not match.", alg, rp.PartNumber)
				}
			}
		}
		if fail != nil {
			break
		}
		parts = append(parts, p)
	}
	if fail == nil {
		u.completing = true
	}
	s.mu.Unlock()
	if fail != nil {
		q.fail(fail.on(q.bucket, q.object))
		return
	}
	release := func() {
		s.mu.Lock()
		if cur := s.uploads[id]; cur == u {
			u.completing = false
		}
		s.mu.Unlock()
	}
	rc, entry, e := s.assemble(q, u, parts)
	if e != nil {
		release()
		q.fail(e.on(q.bucket, q.object))
		return
	}
	defer rc.discard()
	s.mu.Lock()
	if s.uploads[id] != u {
		s.mu.Unlock()
		q.fail(apiErr("NoSuchUpload").on(q.bucket, q.object))
		return
	}
	e = s.commitLocked(q, q.bucket, q.object, entry, rc, "complete_multipart", "")
	if e == nil {
		s.dropUpload(id)
	} else {
		u.completing = false
	}
	s.mu.Unlock()
	if e != nil {
		q.fail(e.on(q.bucket, q.object))
		return
	}
	res := completeResult{Location: "http://" + q.r.Host + "/" + q.bucket + "/" + q.object, Bucket: q.bucket,
		Key: q.object, ETag: `"` + entry.ETag + `"`}
	for alg, v := range entry.Checksums {
		switch alg {
		case "CRC32":
			res.ChecksumCRC32 = v
		case "CRC32C":
			res.ChecksumCRC32C = v
		case "CRC64NVME":
			res.ChecksumCRC64NVME = v
		case "SHA1":
			res.ChecksumSHA1 = v
		case "SHA256":
			res.ChecksumSHA256 = v
		}
	}
	q.writeXML(http.StatusOK, res)
}

// assemble concatenates the parts into one received body and computes the ETag (MD5 of the
// parts' binary MD5s, then -<parts>) and, for an upload with a checksum algorithm, the composite
// checksum. A checksum header on the complete request must equal the composite (with or without
// its -<parts> suffix) or the full-object checksum.
func (s *Server) assemble(q *request, u *upload, parts []*part) (*received, *index.Entry, *APIError) {
	var total int64
	for _, p := range parts {
		total += p.size
	}
	acct := q.acct
	if !acct.reserve(pages(total)) {
		return nil, nil, apiErr("StorageFull")
	}
	rc := &received{acct: acct, reserved: pages(total)}
	f, err := os.CreateTemp(filepath.Join(s.cfg.DataDir, "tmp"), "mpu-")
	if err != nil {
		acct.release(rc.reserved)
		return nil, nil, apiErr("InternalError")
	}
	rc.tmp = f.Name()
	hm, hs := md5.New(), sha256.New()
	writers := []io.Writer{f, hm, hs}
	var full hash.Hash
	headerAlg, headerVal := "", ""
	for name, values := range q.r.Header {
		if a, ok := checksum.FromHeader(name); ok && len(values) > 0 {
			headerAlg, headerVal = a, values[0]
		}
	}
	if headerAlg != "" {
		full = checksum.New(headerAlg)
		writers = append(writers, full)
	}
	w := io.MultiWriter(writers...)
	etagSum := md5.New()
	for _, p := range parts {
		in, err := os.Open(p.path)
		if err == nil {
			_, err = copyBuffered(w, in)
			in.Close()
		}
		if err != nil {
			f.Close()
			rc.discard()
			return nil, nil, apiErr("InternalError")
		}
		etagSum.Write(p.md5)
	}
	if err := f.Close(); err != nil {
		rc.discard()
		return nil, nil, apiErr("InternalError")
	}
	rc.size, rc.md5, rc.sha256 = total, hm.Sum(nil), hex.EncodeToString(hs.Sum(nil))
	entry := &index.Entry{Size: total, ETag: fmt.Sprintf("%s-%d", hex.EncodeToString(etagSum.Sum(nil)), len(parts)),
		MD5: hex.EncodeToString(rc.md5), SHA256: rc.sha256, ContentType: u.contentType, Meta: u.meta}
	composite := func(alg string) string {
		h := checksum.New(alg)
		for _, p := range parts {
			raw, err := base64.StdEncoding.DecodeString(p.checksums[alg])
			if err != nil || len(raw) == 0 {
				return ""
			}
			h.Write(raw)
		}
		return checksum.Encode(h.Sum(nil))
	}
	if u.alg != "" {
		if c := composite(u.alg); c != "" {
			entry.Checksums = map[string]string{u.alg: fmt.Sprintf("%s-%d", c, len(parts))}
		}
	}
	if headerAlg != "" {
		c := composite(headerAlg)
		fullValue := checksum.Encode(full.Sum(nil))
		suffixed := fmt.Sprintf("%s-%d", c, len(parts))
		switch {
		case c != "" && (headerVal == c || headerVal == suffixed):
			entry.Checksums = map[string]string{headerAlg: suffixed}
		case headerVal == fullValue:
			entry.Checksums = map[string]string{headerAlg: fullValue}
		default:
			rc.discard()
			return nil, nil, apiErr("BadDigest", "The %s you specified did not match the calculated checksum.", headerAlg)
		}
	}
	return rc, entry, nil
}

func (s *Server) abortMultipart(q *request, id string) {
	if !q.can("write", q.bucket) {
		q.fail(apiErr("AccessDenied").on(q.bucket, q.object))
		return
	}
	s.mu.Lock()
	u := s.liveUpload(q, id)
	if u == nil {
		s.mu.Unlock()
		q.fail(apiErr("NoSuchUpload").on(q.bucket, q.object))
		return
	}
	s.dropUpload(id)
	s.mu.Unlock()
	q.w.WriteHeader(http.StatusNoContent)
}
