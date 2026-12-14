package portal

import (
	"net/http"
	"strings"
	"testing"
	"time"
)

func TestRedactHeadersShowsOnlyRelayboxHeaders(t *testing.T) {
	h := http.Header{}
	h.Set("Content-Type", "application/json")
	h.Set("X-Relay-Event-Type", "invoice.paid")
	h.Set("X-Relay-Signature", "t=1767225600,v1=abc123,v1=def456")
	h.Set("Authorization", "Bearer customer-secret")
	h.Set("X-Partner-Token", "tok_123")
	got := RedactHeaders(h)
	byName := map[string]HeaderView{}
	for _, v := range got {
		byName[v.Name] = v
	}
	if v := byName["Content-Type"]; v.Value != "application/json" || v.Redacted {
		t.Errorf("content type: %+v", v)
	}
	if v := byName["X-Relay-Event-Type"]; v.Value != "invoice.paid" {
		t.Errorf("event type: %+v", v)
	}
	if v := byName["X-Relay-Signature"]; v.Value != "t=1767225600,v1=[redacted],v1=[redacted]" || !v.Redacted {
		t.Errorf("signature: %+v", v)
	}
	for _, name := range []string{"Authorization", "X-Partner-Token"} {
		if v := byName[name]; v.Value != "[redacted]" || !v.Redacted {
			t.Errorf("%s shown: %+v", name, v)
		}
	}
	for i := 1; i < len(got); i++ {
		if got[i-1].Name > got[i].Name {
			t.Fatal("headers not sorted")
		}
	}
}

func TestSentHeadersMatchTheSender(t *testing.T) {
	at := time.Date(2026, 3, 1, 12, 0, 0, 0, time.UTC)
	h := sentHeaders("dlv-1", "evt-1", "order.paid", 3, true, at)
	for name, want := range map[string]string{"X-Relay-Delivery": "dlv-1", "X-Relay-Event": "evt-1",
		"X-Relay-Attempt": "3", "X-Relay-Replay": "true", "User-Agent": "relaybox-webhooks/1.0"} {
		if got := h.Get(name); got != want {
			t.Errorf("%s = %q, want %q", name, got, want)
		}
	}
	if !strings.HasPrefix(h.Get("X-Relay-Signature"), "t=1772366400,") {
		t.Errorf("signature header %q", h.Get("X-Relay-Signature"))
	}
	if sentHeaders("d", "e", "t", 1, false, at).Get("X-Relay-Replay") != "" {
		t.Error("a first attempt is not marked as a replay")
	}
}

func TestCursorRoundTrip(t *testing.T) {
	c := cursor{After: "evt_123", At: time.Date(2026, 3, 1, 12, 0, 0, 5, time.UTC)}
	got, err := decodeCursor(c.encode())
	if err != nil || got.After != c.After || !got.At.Equal(c.At) {
		t.Fatalf("round trip: %+v, %v", got, err)
	}
	if _, err := decodeCursor("%%%"); err == nil {
		t.Fatal("garbage accepted as a cursor")
	}
	if c, err := decodeCursor(""); err != nil || c.After != "" {
		t.Fatal("no cursor is the first page")
	}
}

func TestPageParams(t *testing.T) {
	for q, ok := range map[string]bool{"": true, "limit=1": true, "limit=100": true, "limit=0": false, "limit=101": false,
		"limit=x": false} {
		r, _ := http.NewRequest("GET", "/v1/endpoints?"+q, nil)
		if _, _, err := pageParams(r); (err == nil) != ok {
			t.Errorf("%q: %v", q, err)
		}
	}
}

func TestLimiterBurstsThenRefills(t *testing.T) {
	l := NewLimiter(Limits{Rate: 2, Burst: 3, Idle: time.Minute})
	now := time.Date(2026, 3, 1, 12, 0, 0, 0, time.UTC)
	for i := 0; i < 3; i++ {
		if _, ok := l.Allow("key-a", now); !ok {
			t.Fatalf("request %d of the burst refused", i+1)
		}
	}
	wait, ok := l.Allow("key-a", now)
	if ok || wait != 500*time.Millisecond {
		t.Fatalf("over the burst: ok %v, wait %v", ok, wait)
	}
	if _, ok := l.Allow("key-b", now); !ok {
		t.Fatal("another key shares the first's bucket")
	}
	if _, ok := l.Allow("key-a", now.Add(500*time.Millisecond)); !ok {
		t.Fatal("not refilled after the wait")
	}
	l.Allow("key-c", now.Add(2*time.Minute))
	if l.Keys() != 1 {
		t.Fatalf("idle buckets kept: %d", l.Keys())
	}
}

func TestEndpointURLs(t *testing.T) {
	for raw, ok := range map[string]bool{
		"https://hooks.example.com/relay":      true,
		"http://10.0.0.5:8080/in":              true,
		"ftp://x/y":                            false,
		"https://user:pass@hooks.example.com":  false,
		"not a url":                            false,
		"https://" + strings.Repeat("a", 2050): false,
	} {
		if err := checkEndpointURL(raw); (err == nil) != ok {
			t.Errorf("%q: %v", raw, err)
		}
	}
}

func TestEventTypes(t *testing.T) {
	for typ, ok := range map[string]bool{"relay.test": true, "invoice.paid": true, "Invoice.Paid": false, "a..b": false,
		strings.Repeat("a", 129): false} {
		if validEventType(typ) != ok {
			t.Errorf("%q", typ)
		}
	}
}

func TestProblemText(t *testing.T) {
	p := invalid("url", "an http(s) URL")
	if p.Status != 422 || !strings.Contains(p.Error(), "url: an http(s) URL") {
		t.Fatalf("%v", p)
	}
	if retryAfterHeader(1500*time.Millisecond) != "2" || retryAfterHeader(0) != "1" {
		t.Fatal("Retry-After rounds up to whole seconds")
	}
}
