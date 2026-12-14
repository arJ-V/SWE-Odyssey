package s3api

import (
	"encoding/base64"
	"encoding/xml"
	"net/http"
	"strconv"
	"strings"

	"odyssey/blobstore/internal/index"
)

const s3NS = "http://s3.amazonaws.com/doc/2006-03-01/"

type owner struct {
	ID          string `xml:"ID"`
	DisplayName string `xml:"DisplayName"`
}

var storeOwner = owner{ID: "odyssey", DisplayName: "odyssey"}

// validBucketName applies S3's bucket naming rules (3-63 of a-z 0-9 . -, alphanumeric ends,
// no "..", not an IP address, no reserved prefix or suffix).
func validBucketName(name string) bool {
	if len(name) < 3 || len(name) > 63 || strings.Contains(name, "..") || looksLikeIP(name) {
		return false
	}
	for i := 0; i < len(name); i++ {
		c := name[i]
		alnum := ('a' <= c && c <= 'z') || ('0' <= c && c <= '9')
		if !alnum && c != '.' && c != '-' {
			return false
		}
		if (i == 0 || i == len(name)-1) && !alnum {
			return false
		}
	}
	for _, p := range []string{"xn--", "sthree-"} {
		if strings.HasPrefix(name, p) {
			return false
		}
	}
	for _, sfx := range []string{"-s3alias", "--ol-s3", "--x-s3"} {
		if strings.HasSuffix(name, sfx) {
			return false
		}
	}
	return true
}

type listBucketsResult struct {
	XMLName xml.Name      `xml:"http://s3.amazonaws.com/doc/2006-03-01/ ListAllMyBucketsResult"`
	Owner   owner         `xml:"Owner"`
	Buckets []bucketEntry `xml:"Buckets>Bucket"`
}

type bucketEntry struct {
	Name         string `xml:"Name"`
	CreationDate string `xml:"CreationDate"`
}

func (s *Server) listBuckets(q *request) {
	res := listBucketsResult{Owner: storeOwner, Buckets: []bucketEntry{}}
	s.mu.RLock()
	for _, n := range s.bucketNames() {
		res.Buckets = append(res.Buckets, bucketEntry{n, index.FormatTime(s.buckets[n].Created)})
	}
	s.mu.RUnlock()
	q.writeXML(http.StatusOK, res)
}

// cloneBase splits "<base>--<label>"; ok is false for an ordinary name.
func cloneBase(name string) (base, label string, ok bool) {
	return strings.Cut(name, "--")
}

func (s *Server) createBucket(q *request) {
	name := q.bucket
	if !validBucketName(name) {
		q.fail(apiErr("InvalidBucketName").on(name, ""))
		return
	}
	if !q.can("create", name) {
		q.fail(apiErr("AccessDenied").on(name, ""))
		return
	}
	if strings.EqualFold(q.r.Header.Get("X-Amz-Bucket-Object-Lock-Enabled"), "true") {
		q.fail(apiErr("NotImplemented", "Object Lock is not supported.").on(name, ""))
		return
	}
	// The optional CreateBucketConfiguration: only us-east-1 (or none).
	body, e := q.readSmallBody(64 << 10)
	if e != nil {
		q.fail(e.on(name, ""))
		return
	}
	if len(strings.TrimSpace(string(body))) > 0 {
		var conf struct {
			Location string `xml:"LocationConstraint"`
		}
		if err := xml.Unmarshal(body, &conf); err != nil {
			q.fail(apiErr("MalformedXML").on(name, ""))
			return
		}
		if conf.Location != "" && conf.Location != Region {
			q.fail(apiErr("InvalidArgument", "This store has one region, %s.", Region).on(name, ""))
			return
		}
	}
	base, label, clone := cloneBase(name)
	if clone && (strings.Contains(label, "--") || label == "") {
		q.fail(apiErr("InvalidBucketName", "A clone of a clone is refused: a clone bucket is named <base>--<label>, and the label may not contain '--'.").on(name, ""))
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.buckets[name] != nil {
		q.fail(apiErr("BucketAlreadyOwnedByYou").on(name, ""))
		return
	}
	if clone && s.buckets[base] == nil {
		q.fail(apiErr("NoSuchBucket", "The base bucket %s of the clone %s does not exist.", base, name).on(base, ""))
		return
	}
	seq, at := s.tick()
	created := s.writeTime(q, at)
	if clone {
		c := s.buckets[base].Copy(name, created, base)
		for _, k := range c.Keys() {
			s.ref(c.Get(k))
		}
		s.buckets[name] = c
		s.record(q, seq, at, "clone_bucket", name, "", nil, base)
	} else {
		s.buckets[name] = index.NewBucket(name, created, "")
		s.record(q, seq, at, "create_bucket", name, "", nil, "")
	}
	h := q.w.Header()
	h.Set("Location", "/"+name)
	h.Set("Content-Length", "0")
	q.w.WriteHeader(http.StatusOK)
}

func (s *Server) deleteBucket(q *request) {
	name := q.bucket
	if !q.can("create", name) {
		q.fail(apiErr("AccessDenied").on(name, ""))
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	b := s.buckets[name]
	if b == nil {
		q.fail(apiErr("NoSuchBucket").on(name, ""))
		return
	}
	if b.Len() > 0 {
		q.fail(apiErr("BucketNotEmpty").on(name, ""))
		return
	}
	for id, u := range s.uploads {
		if u.bucket == name {
			s.dropUpload(id)
		}
	}
	delete(s.buckets, name)
	seq, at := s.tick()
	s.record(q, seq, at, "delete_bucket", name, "", nil, "")
	q.w.WriteHeader(http.StatusNoContent)
}

// bucketFor checks a bucket-level grant and existence.
func (s *Server) bucketFor(q *request, grant string) *index.Bucket {
	if !q.can(grant, q.bucket) {
		q.fail(apiErr("AccessDenied").on(q.bucket, ""))
		return nil
	}
	s.mu.RLock()
	b := s.buckets[q.bucket]
	s.mu.RUnlock()
	if b == nil {
		q.fail(apiErr("NoSuchBucket").on(q.bucket, ""))
	}
	return b
}

func (s *Server) headBucket(q *request) {
	if s.bucketFor(q, "any") == nil {
		return
	}
	h := q.w.Header()
	h.Set("X-Amz-Bucket-Region", Region)
	h.Set("Content-Length", "0")
	q.w.WriteHeader(http.StatusOK)
}

type locationResult struct {
	XMLName  xml.Name `xml:"http://s3.amazonaws.com/doc/2006-03-01/ LocationConstraint"`
	Location string   `xml:",chardata"`
}

func (s *Server) getBucketLocation(q *request) {
	if s.bucketFor(q, "any") == nil {
		return
	}
	q.writeXML(http.StatusOK, locationResult{})
}

type versioningResult struct {
	XMLName xml.Name `xml:"http://s3.amazonaws.com/doc/2006-03-01/ VersioningConfiguration"`
}

func (s *Server) getBucketVersioning(q *request) {
	if s.bucketFor(q, "any") == nil {
		return
	}
	q.writeXML(http.StatusOK, versioningResult{})
}

type listV2Result struct {
	XMLName               xml.Name       `xml:"http://s3.amazonaws.com/doc/2006-03-01/ ListBucketResult"`
	Name                  string         `xml:"Name"`
	Prefix                string         `xml:"Prefix"`
	Delimiter             string         `xml:"Delimiter,omitempty"`
	MaxKeys               int            `xml:"MaxKeys"`
	EncodingType          string         `xml:"EncodingType,omitempty"`
	KeyCount              int            `xml:"KeyCount"`
	IsTruncated           bool           `xml:"IsTruncated"`
	ContinuationToken     string         `xml:"ContinuationToken,omitempty"`
	NextContinuationToken string         `xml:"NextContinuationToken,omitempty"`
	StartAfter            string         `xml:"StartAfter,omitempty"`
	Contents              []listEntry    `xml:"Contents"`
	CommonPrefixes        []commonPrefix `xml:"CommonPrefixes"`
}

type listEntry struct {
	Key          string `xml:"Key"`
	LastModified string `xml:"LastModified"`
	ETag         string `xml:"ETag"`
	Size         int64  `xml:"Size"`
	Owner        *owner `xml:"Owner,omitempty"`
	StorageClass string `xml:"StorageClass"`
}

type commonPrefix struct {
	Prefix string `xml:"Prefix"`
}

// urlEncode is the encoding-type=url form: unreserved characters and '/' stay, a space is '+',
// everything else %XX (what both minio-go's and botocore's decoders undo).
func urlEncode(s string) string {
	var b strings.Builder
	for i := 0; i < len(s); i++ {
		c := s[i]
		switch {
		case ('A' <= c && c <= 'Z') || ('a' <= c && c <= 'z') || ('0' <= c && c <= '9') ||
			c == '-' || c == '_' || c == '.' || c == '~' || c == '/':
			b.WriteByte(c)
		case c == ' ':
			b.WriteByte('+')
		default:
			b.WriteByte('%')
			b.WriteByte(upperHexDigits[c>>4])
			b.WriteByte(upperHexDigits[c&15])
		}
	}
	return b.String()
}

const upperHexDigits = "0123456789ABCDEF"

func (s *Server) listObjectsV2(q *request) {
	query := q.r.URL.Query()
	p := index.ListParams{Prefix: query.Get("prefix"), Delimiter: query.Get("delimiter"),
		StartAfter: query.Get("start-after"), MaxKeys: 1000}
	if v := query.Get("max-keys"); v != "" {
		n, err := strconv.Atoi(v)
		if err != nil || n < 0 {
			q.fail(apiErr("InvalidArgument", "max-keys must be a non-negative integer.").on(q.bucket, ""))
			return
		}
		if n < p.MaxKeys {
			p.MaxKeys = n
		}
	}
	enc := query.Get("encoding-type")
	if enc != "" && enc != "url" {
		q.fail(apiErr("InvalidArgument", "Invalid encoding type: %s.", enc).on(q.bucket, ""))
		return
	}
	token := query.Get("continuation-token")
	if token != "" {
		raw, err := base64.StdEncoding.DecodeString(token)
		if err != nil || len(raw) == 0 {
			q.fail(apiErr("InvalidArgument", "The continuation token provided is incorrect.").on(q.bucket, ""))
			return
		}
		p.Token = string(raw)
	}
	if !q.can("list", q.bucket) {
		q.fail(apiErr("AccessDenied").on(q.bucket, ""))
		return
	}
	s.mu.RLock()
	b := s.buckets[q.bucket]
	if b == nil {
		s.mu.RUnlock()
		q.fail(apiErr("NoSuchBucket").on(q.bucket, ""))
		return
	}
	page := b.List(p)
	s.mu.RUnlock()
	code := func(v string) string {
		if enc == "url" {
			return urlEncode(v)
		}
		return v
	}
	res := listV2Result{Name: q.bucket, Prefix: code(p.Prefix), Delimiter: code(p.Delimiter), MaxKeys: p.MaxKeys,
		EncodingType: enc, IsTruncated: page.Truncated, ContinuationToken: token, StartAfter: code(p.StartAfter),
		KeyCount: len(page.Contents) + len(page.CommonPrefixes)}
	if page.Truncated {
		res.NextContinuationToken = base64.StdEncoding.EncodeToString([]byte(page.Last))
	}
	withOwner := query.Get("fetch-owner") == "true"
	for _, it := range page.Contents {
		le := listEntry{Key: code(it.Key), LastModified: index.FormatTime(it.Entry.LastModified),
			ETag: `"` + it.Entry.ETag + `"`, Size: it.Entry.Size, StorageClass: "STANDARD"}
		if withOwner {
			o := storeOwner
			le.Owner = &o
		}
		res.Contents = append(res.Contents, le)
	}
	for _, cp := range page.CommonPrefixes {
		res.CommonPrefixes = append(res.CommonPrefixes, commonPrefix{code(cp)})
	}
	q.writeXML(http.StatusOK, res)
}
