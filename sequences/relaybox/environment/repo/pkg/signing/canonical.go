// Package signing builds and signs the canonical string of a webhook request (docs/signing.md,
// ADR 0003). Every request to a receiver is signed here, through internal/delivery.Sender; the
// customer SDK (sdk/go/relaysig) verifies the same string, and both must reproduce
// sdk/go/relaysig/testdata/vectors.json (`relayctl verify`, H3-vectors).
package signing

import (
	"crypto/sha256"
	"encoding/hex"
	"strconv"
	"strings"
)

// Version is the canonical string's version, the "v1" of the signature header.
const Version = "v1"

// Canonical is canonical string v1 of a request:
//
//	v1\n<delivery id>\n<t>\n<signed header lines>\n\n<hex sha256 of body>
//
// with t the platform time in Unix seconds. The signed header block is empty: no header is
// signed yet (docs/signing.md, "Signed headers").
func Canonical(deliveryID string, t int64, body []byte) string {
	sum := sha256.Sum256(body)
	var b strings.Builder
	b.WriteString(Version)
	b.WriteByte('\n')
	b.WriteString(deliveryID)
	b.WriteByte('\n')
	b.WriteString(strconv.FormatInt(t, 10))
	b.WriteByte('\n')
	b.WriteString("") // signed header lines
	b.WriteString("\n\n")
	b.WriteString(hex.EncodeToString(sum[:]))
	return b.String()
}
