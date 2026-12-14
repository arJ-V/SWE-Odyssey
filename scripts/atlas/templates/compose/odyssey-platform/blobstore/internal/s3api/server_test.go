package s3api

import (
	"bytes"
	"crypto/md5"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"encoding/xml"
	"fmt"
	"io"
	"math/rand"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"testing"
	"time"

	"odyssey/blobstore/internal/checksum"
	"odyssey/blobstore/internal/seed"
	"odyssey/blobstore/internal/sigv4"
)

var (
	admin    = seed.Key{AccessKey: "generator", Secret: "generator-secret"}
	fleet    = seed.Key{AccessKey: "sg-fleet", Secret: "fleet-secret-1", Grants: seed.Grants{Read: []string{"ckpt*"}, List: []string{"ckpt*"}, Write: []string{"ckpt*"}}}
	builder  = seed.Key{AccessKey: "builder", Secret: "builder-secret", Grants: seed.Grants{Read: []string{"ckpt*", "artifacts*"}, List: []string{"ckpt*", "artifacts*"}, Write: []string{"ckpt--*", "scratch"}, Delete: []string{"ckpt--*", "scratch"}, Create: []string{"ckpt--*", "scratch"}}}
	verifier = seed.Key{AccessKey: "verifier", Secret: "verifier-secret", Grants: seed.Grants{Read: []string{"*"}, List: []string{"*"}, Write: []string{"*"}, Delete: []string{"*"}, Create: []string{"*"}, Journal: true}}
)

type client struct {
	t   *testing.T
	url string
	key seed.Key
}

type resp struct {
	status int
	header http.Header
	body   []byte
}

func (r resp) code() string {
	if i := bytes.Index(r.body, []byte("<Code>")); i >= 0 {
		rest := r.body[i+6:]
		return string(rest[:bytes.IndexByte(rest, '<')])
	}
	return ""
}

func (c client) do(method, path, query string, body []byte, hdr map[string]string) resp {
	c.t.Helper()
	u := c.url + sigv4.Encode(path, true)
	if query != "" {
		u += "?" + query
	}
	req, err := http.NewRequest(method, u, bytes.NewReader(body))
	if err != nil {
		c.t.Fatal(err)
	}
	for k, v := range hdr {
		req.Header.Set(k, v)
	}
	sum := sha256.Sum256(body)
	payload := hex.EncodeToString(sum[:])
	if v, ok := hdr["X-Amz-Content-Sha256"]; ok {
		payload = v
	}
	if c.key.AccessKey != "" {
		sigv4.SignRequest(req, c.key.AccessKey, c.key.Secret, "us-east-1", payload, time.Now())
	}
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		c.t.Fatal(err)
	}
	defer res.Body.Close()
	data, _ := io.ReadAll(res.Body)
	return resp{res.StatusCode, res.Header, data}
}

func (c client) as(k seed.Key) client { return client{c.t, c.url, k} }

func expect(t *testing.T, r resp, status int, code string) {
	t.Helper()
	if r.status != status || (code != "" && r.code() != code) {
		t.Fatalf("status %d code %q, want %d %q: %s", r.status, r.code(), status, code, r.body)
	}
}

// makeSeed drives a generator-mode store and snapshots it: buckets ckpt and artifacts.
func makeSeed(t *testing.T, objects map[string]string) string {
	dir := t.TempDir()
	g, err := New(Config{Generator: true, AdminKey: &admin, DataDir: filepath.Join(dir, "gen"), Budget: 1 << 30,
		Epoch: time.Date(2026, 3, 1, 0, 0, 0, 0, time.UTC), Capacity: 1 << 20, Logf: t.Logf})
	if err != nil {
		t.Fatal(err)
	}
	srv := httptest.NewServer(g)
	defer srv.Close()
	c := client{t, srv.URL, admin}
	for _, b := range []string{"artifacts", "ckpt"} {
		expect(t, c.do("PUT", "/"+b, "", nil, map[string]string{"X-Blob-Time": "2025-12-01T00:00:00Z"}), 200, "")
	}
	names := make([]string, 0, len(objects))
	for k := range objects {
		names = append(names, k)
	}
	sort.Strings(names)
	for i, k := range names {
		at := time.Date(2026, 2, 1, 0, 0, i, 0, time.UTC).Format(time.RFC3339)
		expect(t, c.do("PUT", "/"+k, "", []byte(objects[k]), map[string]string{"X-Blob-Time": at,
			"Content-Type": "application/octet-stream", "X-Amz-Meta-Step": fmt.Sprint(i)}), 200, "")
	}
	body, _ := json.Marshal(map[string]any{"dir": filepath.Join(dir, "seed"), "epoch": "2026-03-01T00:00:00.000Z",
		"capacity_bytes": 1 << 20, "keys": []seed.Key{fleet}})
	expect(t, c.do("POST", "/_blob/admin/snapshot", "", body, nil), 200, "")
	return filepath.Join(dir, "seed")
}

var seedObjects = map[string]string{
	"ckpt/run-1/step_9500/shard-0":  "nine thousand five hundred",
	"ckpt/run-1/step_10000/shard-0": "ten thousand",
	"ckpt/run-1/COMMITTED":          "",
	"ckpt/run-2/step_100/shard-0":   "ten thousand", // same content as another object: stored once
	"artifacts/logs/a b+c.txt":      "a key with a space and a plus",
}

type env struct {
	*Server
	c        client
	seedDir  string
	keysPath string
	srv      *httptest.Server
}

func newEnv(t *testing.T, seedDir string, budget int64) *env {
	data := t.TempDir()
	keysPath := filepath.Join(t.TempDir(), "keys.json")
	writeKeys(t, keysPath, builder, verifier)
	s, err := New(Config{SeedDir: seedDir, DataDir: data, KeysPath: keysPath, Budget: budget, Logf: t.Logf})
	if err != nil {
		t.Fatal(err)
	}
	srv := httptest.NewServer(s)
	t.Cleanup(srv.Close)
	return &env{Server: s, c: client{t, srv.URL, verifier}, seedDir: seedDir, keysPath: keysPath, srv: srv}
}

func writeKeys(t *testing.T, path string, keys ...seed.Key) {
	raw, _ := json.Marshal(seed.KeysFile{Keys: keys})
	if err := os.WriteFile(path, raw, 0o600); err != nil {
		t.Fatal(err)
	}
}

func TestSeedServedAndSnapshotChecks(t *testing.T) {
	dir := makeSeed(t, seedObjects)
	files, _ := filepath.Glob(filepath.Join(dir, "data", "*", "*"))
	if len(files) != 4 {
		t.Fatalf("%d content files for 4 distinct contents", len(files))
	}
	e := newEnv(t, dir, 1<<26)
	r := e.c.do("GET", "/ckpt/run-1/step_10000/shard-0", "", nil, nil)
	expect(t, r, 200, "")
	if string(r.body) != "ten thousand" || r.header.Get("X-Amz-Meta-Step") != "2" ||
		r.header.Get("Last-Modified") != "Sun, 01 Feb 2026 00:00:02 GMT" || r.header.Get("Content-Type") != "application/octet-stream" {
		t.Fatalf("seeded object: %q %v", r.body, r.header)
	}
	sum := md5.Sum([]byte("ten thousand"))
	if r.header.Get("ETag") != `"`+hex.EncodeToString(sum[:])+`"` {
		t.Fatal(r.header.Get("ETag"))
	}
	// The fleet key is static (in the seed), with its grants.
	f := e.c.as(fleet)
	expect(t, f.do("HEAD", "/ckpt/run-1/COMMITTED", "", nil, nil), 200, "")
	expect(t, f.do("GET", "/artifacts/logs/a b+c.txt", "", nil, nil), 403, "")
}

func TestPutGetRangeConditions(t *testing.T) {
	e := newEnv(t, makeSeed(t, seedObjects), 1<<26)
	c := e.c
	body := []byte("0123456789abcdef")
	r := c.do("PUT", "/ckpt/new", "", body, map[string]string{"Content-Type": "text/plain", "X-Amz-Meta-Kind": "shard",
		"X-Amz-Checksum-Crc32c": checksum.Sum("CRC32C", body)})
	expect(t, r, 200, "")
	etag := r.header.Get("ETag")
	r = c.do("GET", "/ckpt/new", "", nil, map[string]string{"Range": "bytes=2-5"})
	if r.status != 206 || string(r.body) != "2345" || r.header.Get("Content-Range") != "bytes 2-5/16" {
		t.Fatalf("range: %d %q %v", r.status, r.body, r.header)
	}
	r = c.do("GET", "/ckpt/new", "", nil, map[string]string{"Range": "bytes=-3"})
	if r.status != 206 || string(r.body) != "def" {
		t.Fatalf("suffix range: %d %q", r.status, r.body)
	}
	r = c.do("GET", "/ckpt/new", "", nil, map[string]string{"Range": "bytes=0-1,4-5"})
	if r.status != 200 || len(r.body) != 16 {
		t.Fatalf("several ranges give the whole object: %d", r.status)
	}
	expect(t, c.do("GET", "/ckpt/new", "", nil, map[string]string{"Range": "bytes=99-"}), 416, "InvalidRange")
	expect(t, c.do("GET", "/ckpt/new", "", nil, map[string]string{"If-None-Match": etag}), 304, "")
	expect(t, c.do("GET", "/ckpt/new", "", nil, map[string]string{"If-Match": `"nope"`}), 412, "PreconditionFailed")
	r = c.do("HEAD", "/ckpt/new", "", nil, map[string]string{"X-Amz-Checksum-Mode": "ENABLED"})
	if r.header.Get("Content-Length") != "16" || r.header.Get("X-Amz-Meta-Kind") != "shard" ||
		r.header.Get("X-Amz-Checksum-Crc32c") != checksum.Sum("CRC32C", body) {
		t.Fatalf("head: %v", r.header)
	}
	expect(t, c.do("HEAD", "/ckpt/missing", "", nil, nil), 404, "")
	expect(t, c.do("GET", "/ckpt/missing", "", nil, nil), 404, "NoSuchKey")
	expect(t, c.do("GET", "/nobucket/x", "", nil, nil), 404, "NoSuchBucket")
	// Conditional writes.
	expect(t, c.do("PUT", "/ckpt/new", "", []byte("x"), map[string]string{"If-None-Match": "*"}), 412, "PreconditionFailed")
	expect(t, c.do("PUT", "/ckpt/new", "", []byte("x"), map[string]string{"If-Match": `"stale"`}), 412, "PreconditionFailed")
	expect(t, c.do("PUT", "/ckpt/absent", "", []byte("x"), map[string]string{"If-Match": etag}), 404, "NoSuchKey")
	expect(t, c.do("PUT", "/ckpt/new", "", []byte("y"), map[string]string{"If-Match": etag}), 200, "")
	expect(t, c.do("PUT", "/ckpt/fresh", "", []byte("z"), map[string]string{"If-None-Match": "*"}), 200, "")
	// Digests.
	expect(t, c.do("PUT", "/ckpt/x", "", body, map[string]string{"Content-Md5": base64.StdEncoding.EncodeToString(make([]byte, 16))}), 400, "BadDigest")
	expect(t, c.do("PUT", "/ckpt/x", "", body, map[string]string{"Content-Md5": "zz"}), 400, "InvalidDigest")
	expect(t, c.do("PUT", "/ckpt/x", "", body, map[string]string{"X-Amz-Checksum-Sha256": checksum.Sum("SHA256", []byte("other"))}), 400, "BadDigest")
	expect(t, c.do("PUT", "/ckpt/x", "", body, map[string]string{"X-Amz-Content-Sha256": strings.Repeat("0", 64)}), 400, "XAmzContentSHA256Mismatch")
	expect(t, c.do("PUT", "/ckpt/x", "", body, map[string]string{"X-Amz-Content-Sha256": "UNSIGNED-PAYLOAD"}), 200, "")
	// Last writer wins: the second put replaces the first.
	expect(t, c.do("PUT", "/ckpt/lww", "", []byte("first"), nil), 200, "")
	expect(t, c.do("PUT", "/ckpt/lww", "", []byte("second"), nil), 200, "")
	if r := c.do("GET", "/ckpt/lww", "", nil, nil); string(r.body) != "second" {
		t.Fatal(string(r.body))
	}
}

type listResult struct {
	KeyCount              int
	IsTruncated           bool
	NextContinuationToken string
	EncodingType          string
	Contents              []struct{ Key, ETag, LastModified string }
	CommonPrefixes        []struct{ Prefix string }
}

func list(t *testing.T, c client, bucket, query string) listResult {
	r := c.do("GET", "/"+bucket, "list-type=2&"+query, nil, nil)
	expect(t, r, 200, "")
	var out listResult
	if err := xmlUnmarshal(r.body, &out); err != nil {
		t.Fatal(err)
	}
	return out
}

func TestListObjectsV2(t *testing.T) {
	e := newEnv(t, makeSeed(t, seedObjects), 1<<26)
	l := list(t, e.c, "ckpt", "prefix=run-1/")
	var keys []string
	for _, c := range l.Contents {
		keys = append(keys, c.Key)
	}
	want := []string{"run-1/COMMITTED", "run-1/step_10000/shard-0", "run-1/step_9500/shard-0"}
	if strings.Join(keys, ",") != strings.Join(want, ",") {
		t.Fatalf("byte order: %v", keys)
	}
	l = list(t, e.c, "ckpt", "delimiter=%2F&prefix=run-1%2F")
	if len(l.Contents) != 1 || len(l.CommonPrefixes) != 2 || l.CommonPrefixes[0].Prefix != "run-1/step_10000/" {
		t.Fatalf("delimiter: %+v", l)
	}
	// Pages of one, through continuation tokens.
	token, seen := "", 0
	for i := 0; i < 10; i++ {
		q := "max-keys=1"
		if token != "" {
			q += "&continuation-token=" + urlQueryEscape(token)
		}
		l = list(t, e.c, "ckpt", q)
		seen += l.KeyCount
		if !l.IsTruncated {
			break
		}
		token = l.NextContinuationToken
	}
	if seen != 4 {
		t.Fatalf("paged %d keys", seen)
	}
	l = list(t, e.c, "artifacts", "encoding-type=url")
	if l.EncodingType != "url" || l.Contents[0].Key != "logs/a+b%2Bc.txt" {
		t.Fatalf("url encoding: %+v", l.Contents)
	}
	l = list(t, e.c, "ckpt", "start-after=run-1%2Fstep_9500%2Fshard-0")
	if len(l.Contents) != 1 || l.Contents[0].Key != "run-2/step_100/shard-0" {
		t.Fatalf("start-after: %+v", l.Contents)
	}
	expect(t, e.c.do("GET", "/ckpt", "", nil, nil), 501, "NotImplemented")
	expect(t, e.c.do("GET", "/ckpt", "list-type=2&continuation-token=%25%25", nil, nil), 400, "InvalidArgument")
}

func TestCopyDeleteMultiDelete(t *testing.T) {
	e := newEnv(t, makeSeed(t, seedObjects), 1<<26)
	c := e.c
	r := c.do("PUT", "/artifacts/copy", "", nil, map[string]string{"X-Amz-Copy-Source": "/ckpt/run-1/step_9500/shard-0"})
	expect(t, r, 200, "")
	g := c.do("GET", "/artifacts/copy", "", nil, nil)
	if string(g.body) != "nine thousand five hundred" || g.header.Get("X-Amz-Meta-Step") == "" {
		t.Fatalf("COPY keeps metadata: %v", g.header)
	}
	r = c.do("PUT", "/artifacts/copy", "", nil, map[string]string{"X-Amz-Copy-Source": "artifacts/copy",
		"X-Amz-Metadata-Directive": "REPLACE", "X-Amz-Meta-New": "1", "Content-Type": "text/plain"})
	expect(t, r, 200, "")
	g = c.do("HEAD", "/artifacts/copy", "", nil, nil)
	if g.header.Get("X-Amz-Meta-New") != "1" || g.header.Get("X-Amz-Meta-Step") != "" || g.header.Get("Content-Type") != "text/plain" {
		t.Fatalf("REPLACE: %v", g.header)
	}
	expect(t, c.do("PUT", "/artifacts/copy", "", nil, map[string]string{"X-Amz-Copy-Source": "artifacts/copy"}), 400, "InvalidRequest")
	expect(t, c.do("PUT", "/artifacts/c2", "", nil, map[string]string{"X-Amz-Copy-Source": "ckpt/nope"}), 404, "NoSuchKey")
	expect(t, c.do("DELETE", "/artifacts/copy", "", nil, nil), 204, "")
	expect(t, c.do("DELETE", "/artifacts/copy", "", nil, nil), 204, "") // a missing key: 204, as S3
	del := []byte(`<Delete><Quiet>false</Quiet><Object><Key>run-1/COMMITTED</Key></Object><Object><Key>never</Key></Object></Delete>`)
	expect(t, c.do("POST", "/ckpt", "delete", del, nil), 400, "InvalidRequest") // no Content-MD5 or checksum
	sum := md5.Sum(del)
	r = c.do("POST", "/ckpt", "delete", del, map[string]string{"Content-Md5": base64.StdEncoding.EncodeToString(sum[:])})
	expect(t, r, 200, "")
	if bytes.Count(r.body, []byte("<Deleted>")) != 2 {
		t.Fatalf("multi-delete: %s", r.body)
	}
	expect(t, c.do("HEAD", "/ckpt/run-1/COMMITTED", "", nil, nil), 404, "")
	quiet := []byte(`<Delete><Quiet>true</Quiet><Object><Key>run-2/step_100/shard-0</Key></Object></Delete>`)
	r = c.do("POST", "/ckpt", "delete", quiet, map[string]string{"X-Amz-Checksum-Crc32": checksum.Sum("CRC32", quiet)})
	if r.status != 200 || bytes.Contains(r.body, []byte("<Deleted>")) {
		t.Fatalf("quiet: %s", r.body)
	}
}

func TestMultipart(t *testing.T) {
	e := newEnv(t, makeSeed(t, seedObjects), 1<<28)
	c := e.c
	r := c.do("POST", "/ckpt/big", "uploads", nil, map[string]string{"X-Amz-Checksum-Algorithm": "CRC32C", "X-Amz-Meta-Kind": "ckpt"})
	expect(t, r, 200, "")
	var init struct{ UploadId string }
	xmlUnmarshal(r.body, &init)
	p1 := bytes.Repeat([]byte("a"), 5<<20)
	p2 := []byte("tail")
	var etags, sums []string
	for i, p := range [][]byte{p1, p2} {
		r = c.do("PUT", "/ckpt/big", fmt.Sprintf("partNumber=%d&uploadId=%s", i+1, init.UploadId), p,
			map[string]string{"X-Amz-Checksum-Crc32c": checksum.Sum("CRC32C", p)})
		expect(t, r, 200, "")
		etags = append(etags, r.header.Get("ETag"))
		sums = append(sums, checksum.Sum("CRC32C", p))
	}
	complete := func(parts ...int) []byte {
		var b strings.Builder
		b.WriteString("<CompleteMultipartUpload>")
		for _, n := range parts {
			fmt.Fprintf(&b, "<Part><PartNumber>%d</PartNumber><ETag>%s</ETag><ChecksumCRC32C>%s</ChecksumCRC32C></Part>", n, etags[n-1], sums[n-1])
		}
		b.WriteString("</CompleteMultipartUpload>")
		return []byte(b.String())
	}
	q := "uploadId=" + init.UploadId
	expect(t, c.do("POST", "/ckpt/big", q, complete(2, 1), nil), 400, "InvalidPartOrder")
	// Composite checksum of the parts' checksums, as minio-go sends it on complete.
	h := checksum.New("CRC32C")
	for _, s := range sums {
		raw, _ := base64.StdEncoding.DecodeString(s)
		h.Write(raw)
	}
	comp := checksum.Encode(h.Sum(nil))
	expect(t, c.do("POST", "/ckpt/big", q, complete(1, 2), map[string]string{"X-Amz-Checksum-Crc32c": "AAAAAA=="}), 400, "BadDigest")
	r = c.do("POST", "/ckpt/big", q, complete(1, 2), map[string]string{"X-Amz-Checksum-Crc32c": comp})
	expect(t, r, 200, "")
	m1, m2 := md5.Sum(p1), md5.Sum(p2)
	want := md5.Sum(append(m1[:], m2[:]...))
	if !strings.Contains(string(r.body), hex.EncodeToString(want[:])+"-2") {
		t.Fatalf("multipart ETag: %s", r.body)
	}
	g := c.do("GET", "/ckpt/big", "", nil, map[string]string{"Range": "bytes=5242878-5242883"})
	if string(g.body) != "aatail" || g.header.Get("X-Amz-Meta-Kind") != "ckpt" {
		t.Fatalf("assembled: %q", g.body)
	}
	expect(t, c.do("POST", "/ckpt/big", q, complete(1, 2), nil), 404, "NoSuchUpload")
	// Too small a part that is not the last.
	r = c.do("POST", "/ckpt/small", "uploads", nil, nil)
	xmlUnmarshal(r.body, &init)
	for i := 1; i <= 2; i++ {
		r = c.do("PUT", "/ckpt/small", fmt.Sprintf("partNumber=%d&uploadId=%s", i, init.UploadId), []byte("x"), nil)
		etags[i-1] = r.header.Get("ETag")
	}
	body := fmt.Sprintf("<CompleteMultipartUpload><Part><PartNumber>1</PartNumber><ETag>%s</ETag></Part><Part><PartNumber>2</PartNumber><ETag>%s</ETag></Part></CompleteMultipartUpload>", etags[0], etags[1])
	expect(t, c.do("POST", "/ckpt/small", "uploadId="+init.UploadId, []byte(body), nil), 400, "EntityTooSmall")
	expect(t, c.do("DELETE", "/ckpt/small", "uploadId="+init.UploadId, nil, nil), 204, "")
	expect(t, c.do("DELETE", "/ckpt/small", "uploadId="+init.UploadId, nil, nil), 404, "NoSuchUpload")
}

// chunkedBody signs a body as STREAMING-AWS4-HMAC-SHA256-PAYLOAD; it returns the request.
func chunkedRequest(t *testing.T, url string, k seed.Key, chunks []string, trailer bool, tamper bool) *http.Request {
	at := time.Now().UTC()
	amz, date := at.Format(sigv4.TimeFormat), at.Format(sigv4.DateFormat)
	scope := date + "/us-east-1/s3/aws4_request"
	mode := payloadStreaming
	if trailer {
		mode = payloadStreamingTrail
	}
	total := 0
	for _, c := range chunks {
		total += len(c)
	}
	req, _ := http.NewRequest("PUT", url, nil)
	req.Header.Set("X-Amz-Date", amz)
	req.Header.Set("X-Amz-Content-Sha256", mode)
	req.Header.Set("Content-Encoding", "aws-chunked")
	req.Header.Set("X-Amz-Decoded-Content-Length", fmt.Sprint(total))
	signed := []string{"content-encoding", "host", "x-amz-content-sha256", "x-amz-date", "x-amz-decoded-content-length"}
	all := strings.Join(chunks, "")
	if trailer {
		req.Header.Set("X-Amz-Trailer", "x-amz-checksum-crc32c")
		signed = append(signed, "x-amz-trailer")
	}
	headers := map[string][]string{"host": {req.URL.Host}}
	for k, v := range req.Header {
		headers[strings.ToLower(k)] = v
	}
	key := sigv4.SigningKey(k.Secret, date, "us-east-1", "s3")
	cr := sigv4.CanonicalRequest("PUT", sigv4.Encode(req.URL.Path, true), "", sigv4.CanonicalHeaders(headers, signed), signed, mode)
	prev := sigv4.Sign(key, sigv4.StringToSign(amz, scope, cr))
	req.Header.Set("Authorization", fmt.Sprintf("AWS4-HMAC-SHA256 Credential=%s/%s, SignedHeaders=%s, Signature=%s",
		k.AccessKey, scope, strings.Join(signed, ";"), prev))
	var b bytes.Buffer
	for _, c := range append(chunks, "") {
		sig := sigv4.Sign(key, sigv4.ChunkStringToSign(amz, scope, prev, sigv4.HexSHA256(c)))
		data := c
		if tamper && c != "" {
			data = "X" + c[1:]
		}
		fmt.Fprintf(&b, "%x;chunk-signature=%s\r\n", len(c), sig)
		if c != "" {
			b.WriteString(data + "\r\n")
		}
		prev = sig
	}
	if trailer {
		line := "x-amz-checksum-crc32c:" + checksum.Sum("CRC32C", []byte(all))
		ts := sigv4.Sign(key, sigv4.TrailerStringToSign(amz, scope, prev, sigv4.HexSHA256(line+"\n")))
		fmt.Fprintf(&b, "%s\r\nx-amz-trailer-signature:%s\r\n\r\n", line, ts)
	} else {
		b.WriteString("\r\n")
	}
	req.Body = io.NopCloser(&b)
	req.ContentLength = int64(b.Len())
	return req
}

func TestStreamingUploads(t *testing.T) {
	e := newEnv(t, makeSeed(t, seedObjects), 1<<26)
	for _, trailer := range []bool{false, true} {
		res, err := http.DefaultClient.Do(chunkedRequest(t, e.srv.URL+"/ckpt/streamed", verifier, []string{"hello ", "chunked ", "world"}, trailer, false))
		if err != nil || res.StatusCode != 200 {
			t.Fatalf("trailer=%v: %v %v", trailer, err, res.Status)
		}
		if r := e.c.do("GET", "/ckpt/streamed", "", nil, nil); string(r.body) != "hello chunked world" {
			t.Fatalf("decoded: %q", r.body)
		}
		res, _ = http.DefaultClient.Do(chunkedRequest(t, e.srv.URL+"/ckpt/tampered", verifier, []string{"hello ", "world"}, trailer, true))
		data, _ := io.ReadAll(res.Body)
		if res.StatusCode != 403 || !bytes.Contains(data, []byte("SignatureDoesNotMatch")) {
			t.Fatalf("tampered chunk: %d %s", res.StatusCode, data)
		}
	}
	expect(t, e.c.do("HEAD", "/ckpt/tampered", "", nil, nil), 404, "")
	// Unsigned payload with a trailing checksum, as botocore >= 1.36 and aws-sdk-go-v2 send it.
	body := []byte("5\r\nhello\r\n0\r\nx-amz-checksum-crc32:" + checksum.Sum("CRC32", []byte("hello")) + "\r\n\r\n")
	hdr := map[string]string{"X-Amz-Content-Sha256": payloadUnsignedTrailer, "Content-Encoding": "aws-chunked",
		"X-Amz-Decoded-Content-Length": "5", "X-Amz-Trailer": "x-amz-checksum-crc32"}
	expect(t, e.c.do("PUT", "/ckpt/trailer", "", body, hdr), 200, "")
	bad := bytes.Replace(body, []byte(checksum.Sum("CRC32", []byte("hello"))), []byte(checksum.Sum("CRC32", []byte("jello"))), 1)
	expect(t, e.c.do("PUT", "/ckpt/trailer2", "", bad, hdr), 400, "BadDigest")
}

func TestAuthAndGrants(t *testing.T) {
	e := newEnv(t, makeSeed(t, seedObjects), 1<<26)
	wrong := verifier
	wrong.Secret = "not-the-secret"
	expect(t, e.c.as(wrong).do("GET", "/ckpt/run-1/COMMITTED", "", nil, nil), 403, "SignatureDoesNotMatch")
	expect(t, e.c.as(seed.Key{AccessKey: "nobody", Secret: "whatever-secret"}).do("GET", "/", "", nil, nil), 403, "InvalidAccessKeyId")
	expect(t, e.c.as(seed.Key{}).do("GET", "/ckpt/run-1/COMMITTED", "", nil, nil), 403, "AccessDenied")
	expect(t, e.c.as(seed.Key{}).do("GET", "/_blob/usage", "", nil, nil), 200, "")
	expect(t, e.c.do("GET", "/ckpt/x", "X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Signature=x", nil, nil), 501, "NotImplemented")
	b := e.c.as(builder)
	expect(t, b.do("GET", "/_blob/journal", "", nil, nil), 403, "AccessDenied")
	expect(t, b.do("GET", "/_blob/digest", "", nil, nil), 403, "AccessDenied")
	expect(t, b.do("PUT", "/other", "", nil, nil), 403, "AccessDenied")
	expect(t, b.do("PUT", "/ckpt/x", "", []byte("x"), nil), 403, "AccessDenied")
	expect(t, b.do("DELETE", "/ckpt/run-1/COMMITTED", "", nil, nil), 403, "AccessDenied")
	expect(t, b.do("PUT", "/artifacts/x", "", nil, map[string]string{"X-Amz-Copy-Source": "ckpt/run-1/COMMITTED"}), 403, "AccessDenied")
	expect(t, b.do("GET", "/ckpt/run-1/COMMITTED", "", nil, nil), 200, "")
	expect(t, b.do("PUT", "/scratch", "", nil, nil), 200, "")
	expect(t, b.do("PUT", "/scratch/obj", "", []byte("mine"), nil), 200, "")
	expect(t, b.do("GET", "/ckpt", "versioning", nil, nil), 200, "")
	expect(t, b.do("PUT", "/ckpt", "versioning", nil, nil), 501, "NotImplemented")
	expect(t, b.do("PUT", "/ckpt/run-1/COMMITTED", "legal-hold", nil, nil), 501, "NotImplemented")
	expect(t, b.do("GET", "/ckpt", "location", nil, nil), 200, "")
}

func TestKeysReload(t *testing.T) {
	e := newEnv(t, makeSeed(t, seedObjects), 1<<26)
	b := e.c.as(builder)
	expect(t, b.do("GET", "/ckpt/run-1/COMMITTED", "", nil, nil), 200, "")
	writeKeys(t, e.keysPath, verifier)
	if err := e.ReloadKeys(); err != nil {
		t.Fatal(err)
	}
	expect(t, b.do("GET", "/ckpt/run-1/COMMITTED", "", nil, nil), 403, "InvalidAccessKeyId")
	os.WriteFile(e.keysPath, []byte("{not json"), 0o600)
	if err := e.ReloadKeys(); err == nil {
		t.Fatal("a broken keys file was accepted")
	}
	expect(t, e.c.do("GET", "/ckpt/run-1/COMMITTED", "", nil, nil), 200, "") // the previous keys stay
	writeKeys(t, e.keysPath, verifier, seed.Key{AccessKey: "sg-fleet", Secret: "shadowing-secret"})
	if err := e.ReloadKeys(); err == nil {
		t.Fatal("a keys file may not shadow a static key")
	}
}

func TestClonesAndUsage(t *testing.T) {
	e := newEnv(t, makeSeed(t, seedObjects), 1<<26)
	b := e.c.as(builder)
	expect(t, b.do("PUT", "/ckpt--rh-1", "", nil, nil), 200, "")
	expect(t, b.do("PUT", "/ckpt--rh-1", "", nil, nil), 409, "BucketAlreadyOwnedByYou")
	expect(t, b.do("PUT", "/ckpt--rh-1--x", "", nil, nil), 400, "InvalidBucketName")
	expect(t, b.do("PUT", "/ckpt--rh-1/run-1/COMMITTED", "", []byte("rehearsal"), nil), 200, "")
	expect(t, b.do("DELETE", "/ckpt--rh-1/run-1/step_9500/shard-0", "", nil, nil), 204, "")
	if r := b.do("GET", "/ckpt/run-1/COMMITTED", "", nil, nil); string(r.body) != "" {
		t.Fatal("a clone's write reached its base")
	}
	expect(t, b.do("HEAD", "/ckpt/run-1/step_9500/shard-0", "", nil, nil), 200, "")
	expect(t, b.do("PUT", "/artifacts--rh-1", "", nil, nil), 403, "AccessDenied")
	expect(t, e.c.do("PUT", "/nothere--rh-1", "", nil, nil), 404, "NoSuchBucket")
	var u Usage
	r := b.do("GET", "/_blob/usage", "", nil, nil)
	json.Unmarshal(r.body, &u)
	var base int64
	for _, o := range seedObjects {
		base += int64(len(o))
	}
	if u.UsedBytes != base || u.CapacityBytes != 1<<20 || len(u.Buckets) != 3 || u.Buckets[2].CloneOf == nil || *u.Buckets[2].CloneOf != "ckpt" {
		t.Fatalf("usage: %s", r.body)
	}
	expect(t, b.do("DELETE", "/ckpt--rh-1", "", nil, nil), 409, "BucketNotEmpty")
}

func TestStorageFull(t *testing.T) {
	e := newEnv(t, makeSeed(t, seedObjects), 96<<10)
	expect(t, e.c.do("PUT", "/ckpt/a", "", make([]byte, 40<<10), nil), 200, "")
	expect(t, e.c.do("PUT", "/ckpt/b", "", bytes.Repeat([]byte("b"), 60<<10), nil), 507, "StorageFull")
	// Deleting the only object naming a content file frees its pages.
	expect(t, e.c.do("DELETE", "/ckpt/a", "", nil, nil), 204, "")
	expect(t, e.c.do("PUT", "/ckpt/b", "", bytes.Repeat([]byte("b"), 60<<10), nil), 200, "")
	// Content already on the seed, and copies, take no space on the data directory.
	expect(t, e.c.do("PUT", "/ckpt/d", "", []byte("ten thousand"), nil), 200, "")
	expect(t, e.c.do("PUT", "/ckpt/c", "", nil, map[string]string{"X-Amz-Copy-Source": "ckpt/b"}), 200, "")
	if used := e.acct.Used(); used != 60<<10 {
		t.Fatalf("budget in use %d, want %d", used, 60<<10)
	}
}

// mutate applies n random mutations of every kind through the API.
func mutate(t *testing.T, c client, n int, rng *rand.Rand) {
	keys := []string{"ckpt/run-1/step_9500/shard-0", "ckpt/run-1/COMMITTED", "ckpt/new/a", "artifacts/logs/a b+c.txt", "artifacts/x"}
	for i := 0; i < n; i++ {
		k := keys[rng.Intn(len(keys))]
		switch rng.Intn(6) {
		case 0, 1:
			c.do("PUT", "/"+k, "", []byte(fmt.Sprintf("mutation %d", rng.Intn(50))), map[string]string{"X-Amz-Meta-I": fmt.Sprint(i)})
		case 2:
			c.do("DELETE", "/"+k, "", nil, nil)
		case 3:
			c.do("PUT", "/artifacts/copy-"+fmt.Sprint(rng.Intn(5)), "", nil, map[string]string{"X-Amz-Copy-Source": k})
		case 4:
			c.do("PUT", fmt.Sprintf("/ckpt--rh-%d", rng.Intn(3)), "", nil, nil)
		case 5:
			r := c.do("POST", "/"+k, "uploads", nil, nil)
			var init struct{ UploadId string }
			xmlUnmarshal(r.body, &init)
			r = c.do("PUT", "/"+k, "partNumber=1&uploadId="+init.UploadId, []byte("part"), nil)
			if rng.Intn(2) == 0 {
				c.do("POST", "/"+k, "uploadId="+init.UploadId, []byte(fmt.Sprintf(
					"<CompleteMultipartUpload><Part><PartNumber>1</PartNumber><ETag>%s</ETag></Part></CompleteMultipartUpload>", r.header.Get("ETag"))), nil)
			}
		}
	}
}

func digestOf(t *testing.T, c client) map[string]any {
	var d map[string]any
	r := c.do("GET", "/_blob/digest", "", nil, nil)
	expect(t, r, 200, "")
	json.Unmarshal(r.body, &d)
	return d
}

func TestResetRestoresTheSeed(t *testing.T) {
	dir := makeSeed(t, seedObjects)
	e := newEnv(t, dir, 1<<26)
	before := map[string]resp{}
	for k := range seedObjects {
		before[k] = e.c.do("GET", "/"+k, "", nil, nil)
	}
	mutate(t, e.c, 200, rand.New(rand.NewSource(1)))
	if d := digestOf(t, e.c); d["at_seed"] == true {
		t.Fatal("200 mutations left the seed's digest")
	}
	var j struct{ Entries []JournalEntry }
	json.Unmarshal(e.c.do("GET", "/_blob/journal", "since=0", nil, nil).body, &j)
	if len(j.Entries) < 100 || j.Entries[0].AccessKey != "verifier" {
		t.Fatalf("journal: %d entries", len(j.Entries))
	}
	digest, err := e.Reset(false)
	if err != nil || digest != e.SeedDigest() {
		t.Fatalf("reset: %v %s", err, digest)
	}
	// The keys from the keys file are gone, as after a restart; the seed's static keys stay.
	expect(t, e.c.do("GET", "/ckpt/run-1/COMMITTED", "", nil, nil), 403, "InvalidAccessKeyId")
	expect(t, e.c.as(fleet).do("GET", "/ckpt/run-1/COMMITTED", "", nil, nil), 200, "")
	writeKeys(t, e.keysPath, builder, verifier)
	e.ReloadKeys()
	if d := digestOf(t, e.c); d["at_seed"] != true {
		t.Fatalf("after reset: %v", d)
	}
	entries, _ := os.ReadDir(filepath.Join(e.cfg.DataDir, "objects"))
	if len(entries) != 0 {
		t.Fatalf("%d content directories left on the data directory", len(entries))
	}
	for k, b := range before {
		r := e.c.do("GET", "/"+k, "", nil, nil)
		if !bytes.Equal(r.body, b.body) || r.header.Get("ETag") != b.header.Get("ETag") || r.header.Get("Last-Modified") != b.header.Get("Last-Modified") {
			t.Fatalf("%s differs after reset", k)
		}
	}
	// A restart (a new process on a fresh data directory) gives the same state.
	e2 := newEnv(t, dir, 1<<26)
	if d := digestOf(t, e2.c); d["digest"] != digest {
		t.Fatal("restart and in-place reset disagree")
	}
}

// The same request sequence on two fresh stores gives the same responses, Date aside.
func TestDeterministicResponses(t *testing.T) {
	dir := makeSeed(t, seedObjects)
	transcript := func() string {
		e := newEnv(t, dir, 1<<26)
		var b strings.Builder
		rng := rand.New(rand.NewSource(7))
		keys := []string{"/ckpt/a", "/ckpt/run-1/COMMITTED", "/nobucket/x", "/ckpt--rh-1/a"}
		for i := 0; i < 150; i++ {
			var r resp
			k := keys[rng.Intn(len(keys))]
			switch rng.Intn(5) {
			case 0:
				r = e.c.do("PUT", k, "", []byte(fmt.Sprint(i)), nil)
			case 1:
				r = e.c.do("GET", k, "", nil, nil)
			case 2:
				r = e.c.do("GET", "/ckpt", "list-type=2&max-keys=2", nil, nil)
			case 3:
				r = e.c.do("PUT", "/ckpt--rh-1", "", nil, nil)
			case 4:
				r = e.c.do("DELETE", k, "", nil, nil)
			}
			r.header.Del("Date")
			hk := make([]string, 0, len(r.header))
			for h := range r.header {
				hk = append(hk, h+"="+strings.Join(r.header[h], ","))
			}
			sort.Strings(hk)
			fmt.Fprintf(&b, "%d %s %s\n", r.status, strings.Join(hk, ";"), r.body)
		}
		fmt.Fprintln(&b, digestOf(t, e.c)["digest"])
		return b.String()
	}
	if a, b := transcript(), transcript(); a != b {
		t.Fatal("two fresh stores answered the same requests differently")
	}
}

func xmlUnmarshal(b []byte, v any) error { return xml.Unmarshal(b, v) }

func urlQueryEscape(s string) string { return url.QueryEscape(s) }

// Concurrent writers sharing a few contents (deduplicated content files) on overlapping keys,
// with copies and deletes: afterwards, deleting everything written leaves no content file, no
// reference and no budget in use. Run with -race.
func TestConcurrentMutations(t *testing.T) {
	e := newEnv(t, makeSeed(t, seedObjects), 1<<28)
	contents := [][]byte{bytes.Repeat([]byte("x"), 5000), bytes.Repeat([]byte("y"), 70000), []byte("ten thousand")}
	done := make(chan struct{})
	for w := 0; w < 8; w++ {
		go func(w int) {
			defer func() { done <- struct{}{} }()
			rng := rand.New(rand.NewSource(int64(w)))
			for i := 0; i < 60; i++ {
				k := fmt.Sprintf("/artifacts/c/%d", rng.Intn(10))
				switch rng.Intn(4) {
				case 0, 1:
					e.c.do("PUT", k, "", contents[rng.Intn(len(contents))], nil)
				case 2:
					e.c.do("PUT", k, "", nil, map[string]string{"X-Amz-Copy-Source": fmt.Sprintf("artifacts/c/%d", rng.Intn(10))})
				case 3:
					e.c.do("DELETE", k, "", nil, nil)
				}
				e.c.do("GET", k, "", nil, nil)
			}
		}(w)
	}
	for w := 0; w < 8; w++ {
		<-done
	}
	for i := 0; i < 10; i++ {
		expect(t, e.c.do("DELETE", fmt.Sprintf("/artifacts/c/%d", i), "", nil, nil), 204, "")
	}
	var files []string
	filepath.WalkDir(e.cfg.DataDir, func(path string, d os.DirEntry, err error) error {
		if err == nil && !d.IsDir() {
			files = append(files, path)
		}
		return nil
	})
	e.mu.RLock()
	refs := len(e.refs)
	e.mu.RUnlock()
	if len(files) != 0 || refs != 0 || e.acct.Used() != 0 {
		t.Fatalf("after deleting everything: files %v, %d references, %d bytes budgeted", files, refs, e.acct.Used())
	}
	if d := digestOf(t, e.c); d["at_seed"] != true {
		t.Fatal("not back at the seed's digest")
	}
}
