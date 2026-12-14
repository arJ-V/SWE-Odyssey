package auditexport

import (
	"encoding/json"
	"strings"
	"testing"
	"time"
)

func TestRedactReplacesSecretNamesAtAnyDepth(t *testing.T) {
	in := []byte(`{"url": "https://x", "secret": "whsec_abc", "nested": {"Token": "t", "items": [{"password": "p", "keep": 1}]}}`)
	var out map[string]any
	if err := json.Unmarshal(RedactJSON(in), &out); err != nil {
		t.Fatal(err)
	}
	if out["secret"] != Redacted || out["url"] != "https://x" {
		t.Fatalf("top level: %v", out)
	}
	nested := out["nested"].(map[string]any)
	if nested["Token"] != Redacted {
		t.Fatalf("names match case-insensitively: %v", nested)
	}
	item := nested["items"].([]any)[0].(map[string]any)
	if item["password"] != Redacted || item["keep"] != float64(1) {
		t.Fatalf("inside arrays: %v", item)
	}
}

func TestRedactJSONOfGarbage(t *testing.T) {
	if got := string(RedactJSON([]byte("{not json"))); got != `"[redacted]"` {
		t.Fatalf("got %s", got)
	}
	if got := string(RedactJSON(nil)); got != "null" {
		t.Fatalf("got %s", got)
	}
}

func TestEncodeJSONLines(t *testing.T) {
	at := time.Date(2026, 3, 1, 12, 0, 0, 0, time.UTC)
	body, err := Encode("jsonl", []Entry{
		{Seq: 7, Kind: "subscription.updated", Aggregate: "subscription", ID: "sub-1", TenantID: "t-a", RecordedAt: at,
			Data: json.RawMessage(`{"paused": true}`)},
		{Seq: 9, Kind: "endpoint.created", Aggregate: "endpoint", ID: "ep-1", TenantID: "t-a", RecordedAt: at,
			Data: json.RawMessage(`null`)},
	})
	if err != nil {
		t.Fatal(err)
	}
	lines := strings.Split(strings.TrimSpace(string(body)), "\n")
	if len(lines) != 2 {
		t.Fatalf("%d lines", len(lines))
	}
	var e Entry
	if err := json.Unmarshal([]byte(lines[0]), &e); err != nil || e.Seq != 7 || e.Kind != "subscription.updated" {
		t.Fatalf("line 0: %+v, %v", e, err)
	}
}

func TestEncodeCEFEscapes(t *testing.T) {
	at := time.Date(2026, 3, 1, 12, 0, 0, 0, time.UTC)
	body, err := Encode("cef", []Entry{{Seq: 3, Kind: "key.created", Aggregate: "key", ID: "key-1", TenantID: "t|a",
		RecordedAt: at, Data: json.RawMessage(`{"note":"a=b\nc"}`)}})
	if err != nil {
		t.Fatal(err)
	}
	line := string(body)
	if !strings.HasPrefix(line, "CEF:0|relaybox|relay|1|key.created|key.created|7|") {
		t.Fatalf("header: %s", line)
	}
	// msg is the entry's JSON, whose newline is already the two characters \n: CEF escapes the backslash.
	if !strings.Contains(line, `cs3=t|a`) || !strings.Contains(line, `a\=b\\nc`) || strings.Count(line, "\n") != 1 {
		t.Fatalf("escaping: %q", line)
	}
	if _, err := Encode("xml", nil); err != nil {
		t.Fatal("no entries never fails")
	}
	if _, err := Encode("xml", []Entry{{}}); err == nil {
		t.Fatal("an unknown format was encoded")
	}
}

func TestValidateSinkSpecs(t *testing.T) {
	good := Spec{TenantID: "t", URL: "https://siem.example/ingest", Aggregates: []string{"subscription", "key", "key"}}
	s, err := validate(good)
	if err != nil || s.Format != "jsonl" || strings.Join(s.Aggregates, ",") != "key,subscription" {
		t.Fatalf("good spec: %+v, %v", s, err)
	}
	for name, bad := range map[string]Spec{
		"ftp url":   {URL: "ftp://x/y"},
		"no host":   {URL: "https:///path"},
		"format":    {URL: "https://x", Format: "xml"},
		"aggregate": {URL: "https://x", Aggregates: []string{"delivery"}},
		"from":      {URL: "https://x", From: "yesterday"},
	} {
		if _, err := validate(bad); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}

func TestRetryAfterGrowsAndCaps(t *testing.T) {
	if retryAfter(0) != 0 || retryAfter(1) != 5*time.Second || retryAfter(2) != 10*time.Second || retryAfter(20) != 10*time.Minute {
		t.Fatalf("%v %v %v %v", retryAfter(0), retryAfter(1), retryAfter(2), retryAfter(20))
	}
}
