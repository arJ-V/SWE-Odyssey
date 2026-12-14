package featread

import (
	"fmt"
	"os"
	"strings"
	"time"
)

// NowEnv is the house clock's variable (featurely/clock.py): when set, it is "now".
const NowEnv = "FEATURELY_NOW"

// Now is the house clock: FEATURELY_NOW when it is set (an ISO-8601 instant with a zone), else the
// system clock; UTC either way. A FEATURELY_NOW that does not parse panics: a sandbox with a broken
// clock must not read today's counters of the wrong day.
func Now() time.Time {
	if text := os.Getenv(NowEnv); strings.TrimSpace(text) != "" {
		t, err := ParseInstant(text)
		if err != nil {
			panic(err)
		}
		return t
	}
	return time.Now().UTC()
}

// ParseInstant reads an ISO-8601 instant with a zone, as featurely.clock.parse does:
// 2025-11-10T06:00:00Z, 2025-11-10T06:00:00.250+00:00. A time without a zone is refused.
func ParseInstant(text string) (time.Time, error) {
	text = strings.TrimSpace(text)
	for _, layout := range []string{time.RFC3339Nano, "2006-01-02T15:04:05.999999999-0700", "2006-01-02T15:04Z07:00"} {
		if t, err := time.Parse(layout, text); err == nil {
			return t.UTC(), nil
		}
	}
	return time.Time{}, fmt.Errorf("%q is not an instant with a zone (2025-11-10T06:00:00Z)", text)
}
