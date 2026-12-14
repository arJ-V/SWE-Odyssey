package gate

import (
	"crypto/sha256"
	"encoding/hex"
	"strings"
)

// lockSum is the sum of deploy/nats/streams.lock without its sum line (as relayctl nats lock writes it).
func lockSum(text string) string {
	var lines []string
	for _, line := range strings.Split(text, "\n") {
		if !strings.HasPrefix(line, "sum: ") {
			lines = append(lines, line)
		}
	}
	sum := sha256.Sum256([]byte(strings.Join(lines, "\n")))
	return hex.EncodeToString(sum[:])
}

// recordedLockSum is the sum recorded in a lock's text, or "" if it has none.
func recordedLockSum(text string) string {
	for _, line := range strings.Split(text, "\n") {
		if strings.HasPrefix(line, "sum: ") {
			return strings.TrimSpace(strings.TrimPrefix(line, "sum: "))
		}
	}
	return ""
}
