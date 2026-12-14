package auditexport

import (
	"bytes"
	"encoding/json"
	"fmt"
	"strings"
	"time"
)

// Entry is one audit_log row as it leaves relaybox.
type Entry struct {
	Seq        int64           `json:"seq"`
	Kind       string          `json:"kind"`
	Aggregate  string          `json:"aggregate"`
	ID         string          `json:"id"`
	TenantID   string          `json:"tenant_id"`
	RecordedAt time.Time       `json:"recorded_at"`
	Data       json.RawMessage `json:"data"`
}

// Encode renders a batch in a sink's format: JSON lines, or one CEF line per entry.
func Encode(format string, entries []Entry) ([]byte, error) {
	var b bytes.Buffer
	for _, e := range entries {
		switch format {
		case "jsonl":
			line, err := json.Marshal(e)
			if err != nil {
				return nil, err
			}
			b.Write(line)
		case "cef":
			b.WriteString(cefLine(e))
		default:
			return nil, fmt.Errorf("format %q", format)
		}
		b.WriteByte('\n')
	}
	return b.Bytes(), nil
}

// cefEscape escapes a CEF extension value: backslash, equals sign and line breaks.
func cefEscape(s string) string {
	r := strings.NewReplacer(`\`, `\\`, `=`, `\=`, "\n", `\n`, "\r", `\r`)
	return r.Replace(s)
}

// cefHeader escapes a CEF header field: backslash and pipe.
func cefHeader(s string) string {
	r := strings.NewReplacer(`\`, `\\`, `|`, `\|`)
	return r.Replace(s)
}

// severity is the CEF severity of a kind: changes to keys and sinks rank higher than data changes.
func severity(kind string) int {
	switch {
	case strings.HasPrefix(kind, "key."), strings.HasPrefix(kind, "audit_sink."):
		return 7
	case strings.HasSuffix(kind, ".deleted"), strings.HasSuffix(kind, "breaker_policy_changed"):
		return 5
	case kind == "event.ingested":
		return 1
	}
	return 3
}

func cefLine(e Entry) string {
	return fmt.Sprintf("CEF:0|relaybox|relay|1|%s|%s|%d|rt=%d cs1Label=aggregate cs1=%s cs2Label=id cs2=%s cs3Label=tenant cs3=%s cn1Label=seq cn1=%d msg=%s",
		cefHeader(e.Kind), cefHeader(e.Kind), severity(e.Kind), e.RecordedAt.UnixMilli(), cefEscape(e.Aggregate),
		cefEscape(e.ID), cefEscape(e.TenantID), e.Seq, cefEscape(string(e.Data)))
}
