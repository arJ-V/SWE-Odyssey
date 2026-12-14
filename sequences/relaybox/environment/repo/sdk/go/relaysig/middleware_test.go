package relaysig

import (
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestMiddlewarePassesVerifiedRequests(t *testing.T) {
	at := time.Unix(1772442000, 0)
	var got string
	h := Middleware([]string{"whsec_m"}, func() time.Time { return at }, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		b, _ := io.ReadAll(r.Body)
		got = string(b)
		w.WriteHeader(http.StatusNoContent)
	}))
	req := httptest.NewRequest("POST", "/hooks", strings.NewReader(`{"a":1}`))
	if err := SignRequest(req.Header, "dlv_1", at.Unix(), []byte(`{"a":1}`), nil, "whsec_m"); err != nil {
		t.Fatal(err)
	}
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusNoContent || got != `{"a":1}` {
		t.Fatalf("verified request: %d, body %q", rec.Code, got)
	}

	bad := httptest.NewRequest("POST", "/hooks", strings.NewReader(`{"a":2}`))
	bad.Header = req.Header.Clone()
	rec = httptest.NewRecorder()
	h.ServeHTTP(rec, bad)
	if rec.Code != http.StatusUnauthorized {
		t.Fatalf("a changed body: %d", rec.Code)
	}

	big := httptest.NewRequest("POST", "/hooks", strings.NewReader(strings.Repeat("x", MaxBody+1)))
	rec = httptest.NewRecorder()
	h.ServeHTTP(rec, big)
	if rec.Code != http.StatusRequestEntityTooLarge {
		t.Fatalf("a body over the limit: %d", rec.Code)
	}
}

func TestSignRequestWithHeadersAndTwoSecrets(t *testing.T) {
	h := http.Header{}
	h.Set("X-Region", "eu")
	body := []byte("{}")
	if err := SignRequest(h, "dlv_2", 1772442000, body, []string{"X-Region"}, "whsec_old", "whsec_new"); err != nil {
		t.Fatal(err)
	}
	if h.Get("X-Relay-Signed-Headers") != "x-region" || strings.Count(h.Get("X-Relay-Signature"), "v1=") != 2 {
		t.Fatalf("headers %v", h)
	}
	for _, s := range []string{"whsec_old", "whsec_new"} {
		if err := Verify(h, body, []string{s}, time.Unix(1772442000, 0)); err != nil {
			t.Fatalf("under %s: %v", s, err)
		}
	}
	h.Set("X-Region", "us")
	if err := Verify(h, body, []string{"whsec_new"}, time.Unix(1772442000, 0)); err == nil {
		t.Fatal("a changed signed header verified")
	}
}
