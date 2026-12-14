package s3api

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"io"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	"odyssey/blobstore/internal/chunked"
	"odyssey/blobstore/internal/sigv4"
)

// Region is the only region the store answers for.
const Region = "us-east-1"

const (
	payloadUnsigned        = "UNSIGNED-PAYLOAD"
	payloadStreaming       = "STREAMING-AWS4-HMAC-SHA256-PAYLOAD"
	payloadStreamingTrail  = "STREAMING-AWS4-HMAC-SHA256-PAYLOAD-TRAILER"
	payloadUnsignedTrailer = "STREAMING-UNSIGNED-PAYLOAD-TRAILER"
)

var hexSHA256 = regexp.MustCompile(`^[0-9a-f]{64}$`)

type authState struct {
	payload string
	key     []byte
	amzDate string
	scope   string
	seedSig string
}

// authenticate checks the request's SigV4 signature and sets the caller's identity.
func (s *Server) authenticate(q *request) *APIError {
	r := q.r
	query := r.URL.Query()
	if query.Has("X-Amz-Algorithm") || query.Has("X-Amz-Signature") || query.Has("AWSAccessKeyId") {
		return apiErr("NotImplemented", "Presigned (query-string) authentication is not supported.")
	}
	header := r.Header.Get("Authorization")
	if header == "" {
		return apiErr("AccessDenied", "Anonymous requests are not accepted.")
	}
	if strings.HasPrefix(header, "AWS ") {
		return apiErr("NotImplemented", "Signature version 2 is not supported; use AWS4-HMAC-SHA256.")
	}
	a, err := sigv4.ParseAuthorization(header)
	if err != nil {
		return apiErr("AuthorizationHeaderMalformed", "The authorization header is malformed: %s.", err.Error())
	}
	if a.Region != Region || a.Service != "s3" {
		return apiErr("AuthorizationHeaderMalformed",
			"The authorization header is malformed; the region '%s' or service '%s' is wrong; expecting '%s' and 's3'.",
			a.Region, a.Service, Region)
	}
	key, admin, ok := s.lookupKey(a.AccessKey)
	if !ok {
		return apiErr("InvalidAccessKeyId")
	}
	amzDate := r.Header.Get("X-Amz-Date")
	if amzDate == "" {
		if t, err := http.ParseTime(r.Header.Get("Date")); err == nil {
			amzDate = t.UTC().Format(sigv4.TimeFormat)
		}
	}
	if _, err := time.Parse(sigv4.TimeFormat, amzDate); err != nil || !strings.HasPrefix(amzDate, a.Date) {
		return apiErr("AuthorizationHeaderMalformed", "The request needs an X-Amz-Date that matches the credential's date.")
	}
	payload := r.Header.Get("X-Amz-Content-Sha256")
	switch {
	case payload == "":
		return apiErr("InvalidRequest", "Missing required header for this request: x-amz-content-sha256.")
	case payload == payloadUnsigned, payload == payloadStreaming, payload == payloadStreamingTrail,
		payload == payloadUnsignedTrailer, hexSHA256.MatchString(payload):
	case strings.HasPrefix(payload, "STREAMING-"):
		return apiErr("NotImplemented", "The payload mode %s is not supported.", payload)
	default:
		return apiErr("InvalidArgument", "x-amz-content-sha256 must be UNSIGNED-PAYLOAD, a STREAMING mode or a hex SHA-256.")
	}
	query2, err := sigv4.CanonicalQuery(r.URL.RawQuery)
	if err != nil {
		return apiErr("InvalidArgument", "The query string is not well-formed.")
	}
	cr := sigv4.CanonicalRequest(r.Method, sigv4.Encode(r.URL.Path, true), query2,
		sigv4.CanonicalHeaders(sigv4.RequestHeaders(r), a.SignedHeaders), a.SignedHeaders, payload)
	signingKey := sigv4.SigningKey(key.Secret, a.Date, a.Region, a.Service)
	scope := a.Scope()
	if want := sigv4.Sign(signingKey, sigv4.StringToSign(amzDate, scope, cr)); !sigv4.Equal(want, a.Signature) {
		return apiErr("SignatureDoesNotMatch")
	}
	q.accessKey, q.key, q.admin = a.AccessKey, key, admin
	q.auth = &authState{payload: payload, key: signingKey, amzDate: amzDate, scope: scope, seedSig: a.Signature}
	return nil
}

var errContentSHA = errors.New("x-amz-content-sha256 mismatch")

type shaReader struct {
	r    io.Reader
	h    hashWriter
	want string
}

type hashWriter interface {
	io.Writer
	Sum([]byte) []byte
}

func (s *shaReader) Read(p []byte) (int, error) {
	n, err := s.r.Read(p)
	s.h.Write(p[:n])
	if err == io.EOF && hex.EncodeToString(s.h.Sum(nil)) != s.want {
		return n, errContentSHA
	}
	return n, err
}

// body is the request's decoded payload, with its decoded length (-1 if unknown); reading it
// to io.EOF verifies the payload hash or every chunk signature.
func (q *request) body() (io.Reader, *chunked.Reader, int64, *APIError) {
	r, a := q.r, q.auth
	switch a.payload {
	case payloadUnsigned:
		return r.Body, nil, r.ContentLength, nil
	case payloadStreaming, payloadStreamingTrail, payloadUnsignedTrailer:
		length := int64(-1)
		if v := r.Header.Get("X-Amz-Decoded-Content-Length"); v != "" {
			n, err := strconv.ParseInt(v, 10, 64)
			if err != nil || n < 0 {
				return nil, nil, 0, apiErr("InvalidArgument", "x-amz-decoded-content-length is not a length.")
			}
			length = n
		}
		var v *chunked.Verifier
		if a.payload != payloadUnsignedTrailer {
			v = &chunked.Verifier{Key: a.key, AmzDate: a.amzDate, Scope: a.scope, Seed: a.seedSig}
		}
		c := chunked.New(r.Body, v, a.payload != payloadStreaming)
		return c, c, length, nil
	default:
		return &shaReader{r: r.Body, h: sha256.New(), want: a.payload}, nil, r.ContentLength, nil
	}
}

// readSmallBody reads a request body of at most limit bytes (XML documents), verified.
func (q *request) readSmallBody(limit int64) ([]byte, *APIError) {
	src, _, _, e := q.body()
	if e != nil {
		return nil, e
	}
	data, err := io.ReadAll(io.LimitReader(src, limit+1))
	if err != nil {
		return nil, bodyError(err)
	}
	if int64(len(data)) > limit {
		return nil, apiErr("InvalidRequest", "The request body is too large.")
	}
	return data, nil
}

func bodyError(err error) *APIError {
	switch {
	case errors.Is(err, chunked.ErrSignature):
		return apiErr("SignatureDoesNotMatch", "A chunk or trailer signature does not match.")
	case errors.Is(err, chunked.ErrFormat):
		return apiErr("IncompleteBody", "The aws-chunked body is malformed.")
	case errors.Is(err, errContentSHA):
		return apiErr("XAmzContentSHA256Mismatch")
	case errors.Is(err, errBudget):
		return apiErr("StorageFull")
	}
	return apiErr("IncompleteBody")
}
