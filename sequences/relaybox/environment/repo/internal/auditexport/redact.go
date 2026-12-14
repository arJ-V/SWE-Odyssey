package auditexport

import (
	"encoding/json"
	"strings"
)

// Redaction: an audit entry's data can name a secret a change made (a key's secret is never in it,
// but a field called "token" or "secret" may hold one in a future kind). Before an entry leaves
// relaybox, every value under such a name is replaced, at any depth. What an entry records is
// decided where it is emitted (ADR 0001); the export only guarantees these names never carry a
// value out.

// Redacted replaces a redacted value.
const Redacted = "[redacted]"

var redactNames = map[string]bool{
	"secret": true, "secrets": true, "signing_secret": true, "token": true, "password": true,
	"authorization": true, "api_key": true, "secret_sealed": true, "token_sealed": true, "response_sealed": true,
}

// redactName reports whether a field of that name has its value replaced.
func redactName(name string) bool { return redactNames[strings.ToLower(name)] }

// Redact returns data with every value under a redacted name replaced.
func Redact(data any) any {
	switch v := data.(type) {
	case map[string]any:
		out := make(map[string]any, len(v))
		for k, inner := range v {
			if redactName(k) {
				out[k] = Redacted
				continue
			}
			out[k] = Redact(inner)
		}
		return out
	case []any:
		out := make([]any, len(v))
		for i, inner := range v {
			out[i] = Redact(inner)
		}
		return out
	}
	return data
}

// RedactJSON redacts a JSON document; a document that does not parse is replaced whole.
func RedactJSON(raw []byte) json.RawMessage {
	if len(raw) == 0 {
		return json.RawMessage("null")
	}
	var v any
	if err := json.Unmarshal(raw, &v); err != nil {
		return json.RawMessage(`"` + Redacted + `"`)
	}
	out, err := json.Marshal(Redact(v))
	if err != nil {
		return json.RawMessage(`"` + Redacted + `"`)
	}
	return out
}
