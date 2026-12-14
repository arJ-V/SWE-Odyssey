// Package check records named conformance checks and prints them as JSON lines.
package check

import (
	"encoding/json"
	"fmt"
	"os"
	"time"
)

// Suite collects results.
type Suite struct {
	Client string
	failed int
	total  int
}

// Run runs fn and records its outcome; fn returns a short detail or an error.
func (s *Suite) Run(name string, fn func() (string, error)) {
	started := time.Now()
	detail, err := fn()
	s.total++
	rec := map[string]any{"client": s.Client, "check": name, "ok": err == nil, "ms": time.Since(started).Milliseconds()}
	if err != nil {
		s.failed++
		rec["error"] = err.Error()
	} else if detail != "" {
		rec["detail"] = detail
	}
	out, _ := json.Marshal(rec)
	fmt.Println(string(out))
}

// Done prints the summary and exits non-zero on any failure.
func (s *Suite) Done() {
	out, _ := json.Marshal(map[string]any{"client": s.Client, "summary": true, "checks": s.total, "failed": s.failed})
	fmt.Println(string(out))
	if s.failed > 0 {
		os.Exit(1)
	}
}

// Env reads a required variable.
func Env(name string) string {
	v := os.Getenv(name)
	if v == "" {
		fmt.Fprintf(os.Stderr, "%s is required\n", name)
		os.Exit(2)
	}
	return v
}

// Errorf is fmt.Errorf.
func Errorf(format string, args ...any) error { return fmt.Errorf(format, args...) }
