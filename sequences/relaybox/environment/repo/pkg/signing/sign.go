package signing

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"strconv"
	"strings"
)

// Header names of a signed request (docs/signing.md).
const (
	HeaderSignature     = "X-Relay-Signature"
	HeaderSignedHeaders = "X-Relay-Signed-Headers"
	HeaderDelivery      = "X-Relay-Delivery"
)

// Sign is the hex HMAC-SHA256 of the canonical string under one endpoint secret.
func Sign(secret, canonical string) string {
	mac := hmac.New(sha256.New, []byte(secret))
	mac.Write([]byte(canonical))
	return hex.EncodeToString(mac.Sum(nil))
}

// SignatureHeader is the value of X-Relay-Signature: "t=<t>,v1=<hex>[,v1=<hex>...]", one v1 per
// signature (a receiver accepts any that matches one of its secrets).
func SignatureHeader(t int64, signatures ...string) string {
	parts := []string{"t=" + strconv.FormatInt(t, 10)}
	for _, s := range signatures {
		parts = append(parts, Version+"="+s)
	}
	return strings.Join(parts, ",")
}
