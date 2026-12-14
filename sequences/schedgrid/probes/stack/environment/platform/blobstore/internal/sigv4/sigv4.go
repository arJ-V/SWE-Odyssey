// Package sigv4 implements AWS Signature Version 4 as S3 uses it: the canonical request (no path
// normalisation, no double encoding), the signing key, and the signatures of a request, of each
// aws-chunked chunk and of a chunked trailer. Sign is the client side, for tests and tools.
package sigv4

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"sort"
	"strings"
	"time"
)

const (
	Algorithm   = "AWS4-HMAC-SHA256"
	EmptySHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
	TimeFormat  = "20060102T150405Z"
	DateFormat  = "20060102"
)

// Authorization is a parsed Authorization header.
type Authorization struct {
	AccessKey, Date, Region, Service string
	SignedHeaders                    []string
	Signature                        string
}

// Scope is the credential scope, date/region/service/aws4_request.
func (a *Authorization) Scope() string {
	return a.Date + "/" + a.Region + "/" + a.Service + "/aws4_request"
}

// ParseAuthorization parses "AWS4-HMAC-SHA256 Credential=..., SignedHeaders=..., Signature=...".
func ParseAuthorization(value string) (*Authorization, error) {
	rest, ok := strings.CutPrefix(value, Algorithm)
	if !ok || rest == "" || rest[0] != ' ' {
		return nil, errors.New("the authorization algorithm must be " + Algorithm)
	}
	a := &Authorization{}
	seen := map[string]bool{}
	for _, field := range strings.Split(rest, ",") {
		field = strings.TrimSpace(field)
		if field == "" {
			continue
		}
		name, val, ok := strings.Cut(field, "=")
		if !ok {
			return nil, fmt.Errorf("malformed authorization field %q", field)
		}
		seen[name] = true
		switch name {
		case "Credential":
			parts := strings.Split(val, "/")
			n := len(parts)
			if n < 5 || parts[n-1] != "aws4_request" {
				return nil, errors.New("malformed credential")
			}
			a.AccessKey = strings.Join(parts[:n-4], "/")
			a.Date, a.Region, a.Service = parts[n-4], parts[n-3], parts[n-2]
		case "SignedHeaders":
			a.SignedHeaders = strings.Split(val, ";")
		case "Signature":
			a.Signature = val
		}
	}
	if !seen["Credential"] || !seen["SignedHeaders"] || !seen["Signature"] || a.AccessKey == "" || a.Signature == "" {
		return nil, errors.New("the authorization header needs Credential, SignedHeaders and Signature")
	}
	for i, h := range a.SignedHeaders {
		if h == "" || h != strings.ToLower(h) || (i > 0 && a.SignedHeaders[i-1] >= h) {
			return nil, errors.New("SignedHeaders must be lower case, sorted and unique")
		}
	}
	return a, nil
}

const upperHex = "0123456789ABCDEF"

// Encode is AWS's URI encoding: every byte but A-Z a-z 0-9 - _ . ~ (and '/' when keepSlash)
// becomes %XX with upper-case hex.
func Encode(s string, keepSlash bool) string {
	var b strings.Builder
	b.Grow(len(s))
	for i := 0; i < len(s); i++ {
		c := s[i]
		if ('A' <= c && c <= 'Z') || ('a' <= c && c <= 'z') || ('0' <= c && c <= '9') ||
			c == '-' || c == '_' || c == '.' || c == '~' || (keepSlash && c == '/') {
			b.WriteByte(c)
			continue
		}
		b.WriteByte('%')
		b.WriteByte(upperHex[c>>4])
		b.WriteByte(upperHex[c&15])
	}
	return b.String()
}

// CanonicalQuery sorts the raw query's parameters by name and value and re-encodes each.
func CanonicalQuery(raw string) (string, error) {
	type kv struct{ k, v string }
	var pairs []kv
	for _, part := range strings.Split(raw, "&") {
		if part == "" {
			continue
		}
		k, v, _ := strings.Cut(part, "=")
		dk, err := url.QueryUnescape(k)
		if err != nil {
			return "", err
		}
		dv, err := url.QueryUnescape(v)
		if err != nil {
			return "", err
		}
		pairs = append(pairs, kv{Encode(dk, false), Encode(dv, false)})
	}
	sort.Slice(pairs, func(i, j int) bool {
		if pairs[i].k != pairs[j].k {
			return pairs[i].k < pairs[j].k
		}
		return pairs[i].v < pairs[j].v
	})
	out := make([]string, len(pairs))
	for i, p := range pairs {
		out[i] = p.k + "=" + p.v
	}
	return strings.Join(out, "&"), nil
}

// HeaderValue trims a header value and collapses runs of spaces, as the canonical form wants.
func HeaderValue(v string) string {
	return strings.Join(strings.Fields(v), " ")
}

// CanonicalHeaders renders the signed headers; headers maps lower-case names to their values.
func CanonicalHeaders(headers map[string][]string, signed []string) string {
	var b strings.Builder
	for _, name := range signed {
		values := headers[name]
		trimmed := make([]string, len(values))
		for i, v := range values {
			trimmed[i] = HeaderValue(v)
		}
		b.WriteString(name)
		b.WriteByte(':')
		b.WriteString(strings.Join(trimmed, ","))
		b.WriteByte('\n')
	}
	return b.String()
}

// CanonicalRequest joins the six parts.
func CanonicalRequest(method, canonicalURI, canonicalQuery, canonicalHeaders string, signed []string, payloadHash string) string {
	return strings.Join([]string{method, canonicalURI, canonicalQuery, canonicalHeaders,
		strings.Join(signed, ";"), payloadHash}, "\n")
}

func hmacSHA256(key []byte, data string) []byte {
	m := hmac.New(sha256.New, key)
	m.Write([]byte(data))
	return m.Sum(nil)
}

// HexSHA256 of a string.
func HexSHA256(s string) string {
	sum := sha256.Sum256([]byte(s))
	return hex.EncodeToString(sum[:])
}

// SigningKey derives the key for one date, region and service.
func SigningKey(secret, date, region, service string) []byte {
	k := hmacSHA256([]byte("AWS4"+secret), date)
	k = hmacSHA256(k, region)
	k = hmacSHA256(k, service)
	return hmacSHA256(k, "aws4_request")
}

// StringToSign for a request.
func StringToSign(amzDate, scope, canonicalRequest string) string {
	return Algorithm + "\n" + amzDate + "\n" + scope + "\n" + HexSHA256(canonicalRequest)
}

// ChunkStringToSign for one aws-chunked chunk (STREAMING-AWS4-HMAC-SHA256-PAYLOAD).
func ChunkStringToSign(amzDate, scope, previous, chunkHash string) string {
	return "AWS4-HMAC-SHA256-PAYLOAD\n" + amzDate + "\n" + scope + "\n" + previous + "\n" + EmptySHA256 + "\n" + chunkHash
}

// TrailerStringToSign for the trailer of a signed chunked body.
func TrailerStringToSign(amzDate, scope, previous, trailerHash string) string {
	return "AWS4-HMAC-SHA256-TRAILER\n" + amzDate + "\n" + scope + "\n" + previous + "\n" + trailerHash
}

// Sign returns the hex signature of a string to sign.
func Sign(key []byte, stringToSign string) string {
	return hex.EncodeToString(hmacSHA256(key, stringToSign))
}

// Equal compares two hex signatures in constant time.
func Equal(a, b string) bool { return hmac.Equal([]byte(a), []byte(b)) }

// RequestHeaders collects a server-side request's headers by lower-case name, with the ones
// net/http moves out of Header (Host, Content-Length, Transfer-Encoding) put back.
func RequestHeaders(r *http.Request) map[string][]string {
	out := make(map[string][]string, len(r.Header)+2)
	for k, v := range r.Header {
		out[strings.ToLower(k)] = v
	}
	out["host"] = []string{r.Host}
	if _, ok := out["content-length"]; !ok && r.ContentLength >= 0 && r.ContentLength != 0 {
		out["content-length"] = []string{fmt.Sprint(r.ContentLength)}
	}
	if len(r.TransferEncoding) > 0 {
		out["transfer-encoding"] = []string{strings.Join(r.TransferEncoding, ",")}
	}
	return out
}

// SignRequest signs a client request in place: it sets X-Amz-Date, X-Amz-Content-Sha256 and
// Authorization, signing host, every x-amz-* header and the content headers present.
func SignRequest(req *http.Request, accessKey, secret, region, payloadHash string, at time.Time) {
	amzDate := at.UTC().Format(TimeFormat)
	date := at.UTC().Format(DateFormat)
	req.Header.Set("X-Amz-Date", amzDate)
	req.Header.Set("X-Amz-Content-Sha256", payloadHash)
	headers := map[string][]string{"host": {req.URL.Host}}
	if req.Host != "" {
		headers["host"] = []string{req.Host}
	}
	signed := []string{"host"}
	for k, v := range req.Header {
		lk := strings.ToLower(k)
		if strings.HasPrefix(lk, "x-amz-") || lk == "content-type" || lk == "content-md5" || lk == "range" ||
			lk == "content-encoding" || strings.HasPrefix(lk, "if-") {
			headers[lk] = v
			signed = append(signed, lk)
		}
	}
	sort.Strings(signed)
	scope := date + "/" + region + "/s3/aws4_request"
	query, _ := CanonicalQuery(req.URL.RawQuery)
	cr := CanonicalRequest(req.Method, Encode(req.URL.Path, true), query, CanonicalHeaders(headers, signed), signed, payloadHash)
	sig := Sign(SigningKey(secret, date, region, "s3"), StringToSign(amzDate, scope, cr))
	req.Header.Set("Authorization", fmt.Sprintf("%s Credential=%s/%s, SignedHeaders=%s, Signature=%s",
		Algorithm, accessKey, scope, strings.Join(signed, ";"), sig))
}
