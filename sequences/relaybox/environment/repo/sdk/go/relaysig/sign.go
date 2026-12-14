package relaysig

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"net/http"
	"sort"
	"strconv"
	"strings"
)

// SignRequest signs a request the way relaybox does, for receivers' own tests: it sets
// X-Relay-Delivery, X-Relay-Signed-Headers (when signed is not empty) and X-Relay-Signature, with one
// v1 per secret. The headers named in signed must already be set on h.
func SignRequest(h http.Header, deliveryID string, t int64, body []byte, signed []string, secrets ...string) error {
	h.Set("X-Relay-Delivery", deliveryID)
	if len(signed) > 0 {
		names := make([]string, len(signed))
		for i, n := range signed {
			names[i] = strings.ToLower(strings.TrimSpace(n))
		}
		sort.Strings(names)
		h.Set("X-Relay-Signed-Headers", strings.Join(names, ","))
	} else {
		h.Del("X-Relay-Signed-Headers")
	}
	lines, err := SignedHeaderLines(h)
	if err != nil {
		return err
	}
	canonical := Canonical(deliveryID, t, lines, body)
	parts := []string{"t=" + strconv.FormatInt(t, 10)}
	for _, s := range secrets {
		mac := hmac.New(sha256.New, []byte(s))
		mac.Write([]byte(canonical))
		parts = append(parts, "v1="+hex.EncodeToString(mac.Sum(nil)))
	}
	h.Set("X-Relay-Signature", strings.Join(parts, ","))
	return nil
}
