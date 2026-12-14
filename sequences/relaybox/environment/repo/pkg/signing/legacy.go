package signing

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
)

// SignBody is the v0 signature: base64 HMAC-SHA256 of the body alone, sent as
// X-Relay-Signature-V0 until the v1 canonical string replaced it (2024). Nothing sends it any
// more; it is kept for receivers that still log v0 values during support cases.
//
// Deprecated: use Canonical and Sign.
func SignBody(secret string, body []byte) string {
	mac := hmac.New(sha256.New, []byte(secret))
	mac.Write(body)
	return base64.StdEncoding.EncodeToString(mac.Sum(nil))
}
