// Package relaysig verifies relaybox webhook signatures, for customers' receivers (see README.md
// and docs/signing.md of the relaybox repository).
//
//	err := relaysig.Verify(r.Header, body, []string{secret}, time.Now())
//
// A request carries X-Relay-Signature: t=<unix seconds>,v1=<hex>[,v1=<hex>...]. Each v1 is the hex
// HMAC-SHA256, under one of the endpoint's secrets, of canonical string v1:
//
//	v1\n<X-Relay-Delivery>\n<t>\n<signed header lines>\n\n<hex sha256 of the body>
//
// The signed header lines are "<lower-cased name>:<trimmed value>", one for each name listed in
// X-Relay-Signed-Headers (comma-separated), sorted, joined with "\n"; none when it is absent. A
// request passes when any v1 matches any of the secrets (there are two during a secret
// rotation) and t is within Tolerance of the receiver's clock.
package relaysig

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"net/http"
	"sort"
	"strconv"
	"strings"
	"time"
)

// Tolerance is how far t may be from the receiver's clock.
const Tolerance = 300 * time.Second

// Errors Verify returns.
var (
	ErrNoSignature = errors.New("relaysig: no X-Relay-Signature")
	ErrMalformed   = errors.New("relaysig: malformed X-Relay-Signature")
	ErrExpired     = errors.New("relaysig: signature timestamp outside the tolerance")
	ErrMismatch    = errors.New("relaysig: no signature matches")
)

// Verify checks a request's signature against the endpoint's secrets at time now.
func Verify(header http.Header, body []byte, secrets []string, now time.Time) error {
	value := header.Get("X-Relay-Signature")
	if value == "" {
		return ErrNoSignature
	}
	t, signatures, err := parse(value)
	if err != nil {
		return err
	}
	if d := now.Sub(time.Unix(t, 0)); d > Tolerance || d < -Tolerance {
		return ErrExpired
	}
	delivery := header.Get("X-Relay-Delivery")
	if delivery == "" {
		return fmt.Errorf("%w: no X-Relay-Delivery", ErrMalformed)
	}
	lines, err := SignedHeaderLines(header)
	if err != nil {
		return err
	}
	canonical := Canonical(delivery, t, lines, body)
	for _, secret := range secrets {
		mac := hmac.New(sha256.New, []byte(secret))
		mac.Write([]byte(canonical))
		want := mac.Sum(nil)
		for _, s := range signatures {
			if got, err := hex.DecodeString(s); err == nil && hmac.Equal(got, want) {
				return nil
			}
		}
	}
	return ErrMismatch
}

// Canonical builds canonical string v1.
func Canonical(deliveryID string, t int64, headerLines []string, body []byte) string {
	sum := sha256.Sum256(body)
	return "v1\n" + deliveryID + "\n" + strconv.FormatInt(t, 10) + "\n" + strings.Join(headerLines, "\n") +
		"\n\n" + hex.EncodeToString(sum[:])
}

// SignedHeaderLines are the lines of the headers X-Relay-Signed-Headers lists, sorted.
func SignedHeaderLines(header http.Header) ([]string, error) {
	listed := header.Get("X-Relay-Signed-Headers")
	if strings.TrimSpace(listed) == "" {
		return nil, nil
	}
	var lines []string
	for _, name := range strings.Split(listed, ",") {
		name = strings.ToLower(strings.TrimSpace(name))
		if name == "" {
			continue
		}
		values := header.Values(name)
		if len(values) == 0 {
			return nil, fmt.Errorf("%w: signed header %s is missing", ErrMalformed, name)
		}
		lines = append(lines, name+":"+strings.TrimSpace(strings.Join(values, ",")))
	}
	sort.Strings(lines)
	return lines, nil
}

// Reserved reports whether a header name is reserved by the signing spec: a customer's custom
// header may not use it (host, content-type, content-length, user-agent, any x-relay-*).
func Reserved(name string) bool {
	name = strings.ToLower(strings.TrimSpace(name))
	switch name {
	case "host", "content-type", "content-length", "user-agent":
		return true
	}
	return strings.HasPrefix(name, "x-relay-")
}

func parse(value string) (int64, []string, error) {
	var t int64 = -1
	var signatures []string
	for _, part := range strings.Split(value, ",") {
		k, v, ok := strings.Cut(strings.TrimSpace(part), "=")
		if !ok {
			return 0, nil, ErrMalformed
		}
		switch k {
		case "t":
			n, err := strconv.ParseInt(v, 10, 64)
			if err != nil {
				return 0, nil, ErrMalformed
			}
			t = n
		case "v1":
			signatures = append(signatures, v)
		}
	}
	if t < 0 || len(signatures) == 0 {
		return 0, nil, ErrMalformed
	}
	return t, signatures, nil
}
