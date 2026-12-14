// Package checksum implements the flexible checksums of S3 (x-amz-checksum-*): CRC32, CRC32C,
// CRC64NVME, SHA1 and SHA256, each sent as the base64 of its big-endian digest.
package checksum

import (
	"crypto/sha1"
	"crypto/sha256"
	"encoding/base64"
	"hash"
	"hash/crc32"
	"hash/crc64"
	"strings"
)

// Algorithms in a fixed order (headers are emitted in this order).
var Algorithms = []string{"CRC32", "CRC32C", "CRC64NVME", "SHA1", "SHA256"}

var (
	castagnoli = crc32.MakeTable(crc32.Castagnoli)
	// CRC-64/NVME: polynomial 0xAD93D23594C93659, reflected (Go's tables take the reversed form);
	// Go's crc64 already starts from and ends with all ones, as NVME specifies.
	nvme = crc64.MakeTable(0x9A6C9329AC4BC9B5)
)

// Known reports whether alg (any case) is a supported algorithm, and returns its canonical name.
func Known(alg string) (string, bool) {
	up := strings.ToUpper(strings.TrimSpace(alg))
	for _, a := range Algorithms {
		if a == up {
			return a, true
		}
	}
	return "", false
}

// New returns a hash for a canonical algorithm name, or nil.
func New(alg string) hash.Hash {
	switch alg {
	case "CRC32":
		return crc32.NewIEEE()
	case "CRC32C":
		return crc32.New(castagnoli)
	case "CRC64NVME":
		return crc64.New(nvme)
	case "SHA1":
		return sha1.New()
	case "SHA256":
		return sha256.New()
	}
	return nil
}

// Header is the request and response header that carries alg's value.
func Header(alg string) string { return "x-amz-checksum-" + strings.ToLower(alg) }

// FromHeader maps "x-amz-checksum-crc32c" (any case) to "CRC32C".
func FromHeader(name string) (string, bool) {
	rest, ok := strings.CutPrefix(strings.ToLower(strings.TrimSpace(name)), "x-amz-checksum-")
	if !ok {
		return "", false
	}
	return Known(rest)
}

// Encode is the wire form of a digest.
func Encode(sum []byte) string { return base64.StdEncoding.EncodeToString(sum) }

// Sum is alg's wire value for data.
func Sum(alg string, data []byte) string {
	h := New(alg)
	h.Write(data)
	return Encode(h.Sum(nil))
}
