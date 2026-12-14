package api

// The read API's conventions (ADR 0010) that do not need a database: ?limit= (default 100, at most
// 1000), times as RFC 3339 or a date, days as dates, and the error body every failure gets.

import (
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func apiTestRequest(query string) *http.Request {
	return httptest.NewRequest("GET", "/v1/anything?"+query, nil)
}

func TestLimit(t *testing.T) {
	for _, tc := range []struct {
		query string
		want  int
	}{
		{"", 100},
		{"limit=", 100},
		{"limit=1", 1},
		{"limit=250", 250},
		{"limit=1000", 1000},
		{"limit=1001", 1000},
		{"limit=50000", 1000},
	} {
		got, err := limit(apiTestRequest(tc.query))
		if err != nil || got != tc.want {
			t.Errorf("%q: %d %v, want %d", tc.query, got, err, tc.want)
		}
	}
	for _, q := range []string{"limit=0", "limit=-5", "limit=ten", "limit=1.5"} {
		_, err := limit(apiTestRequest(q))
		var ae *apiError
		if !errors.As(err, &ae) || ae.status != http.StatusBadRequest || ae.code != "bad_request" {
			t.Errorf("%q: %v, want a 400 bad_request", q, err)
		}
	}
}

func TestTimeParam(t *testing.T) {
	def := time.Date(2100, 1, 1, 0, 0, 0, 0, time.UTC)
	for _, tc := range []struct {
		query string
		want  time.Time
	}{
		{"", def},
		{"from=", def},
		{"from=%20", def},
		{"from=2026-06-09T12:30:00Z", time.Date(2026, 6, 9, 12, 30, 0, 0, time.UTC)},
		{"from=2026-06-09T14:30:00%2B02:00", time.Date(2026, 6, 9, 12, 30, 0, 0, time.UTC)},
		{"from=2026-06-09", time.Date(2026, 6, 9, 0, 0, 0, 0, time.UTC)},
	} {
		got, err := timeParam(apiTestRequest(tc.query), "from", def)
		if err != nil || !got.Equal(tc.want) || got.Location() != time.UTC {
			t.Errorf("%q: %s %v, want %s in UTC", tc.query, got, err, tc.want)
		}
	}
	for _, q := range []string{"from=yesterday", "from=2026-06-09%2012:30", "from=09/06/2026", "from=1781000000"} {
		_, err := timeParam(apiTestRequest(q), "from", def)
		var ae *apiError
		if !errors.As(err, &ae) || ae.status != http.StatusBadRequest || !strings.Contains(ae.message, "from must be an RFC 3339 time or a date") {
			t.Errorf("%q: %v", q, err)
		}
	}
}

func TestDayParam(t *testing.T) {
	d, err := dayParam(apiTestRequest(""), "to", "2100-01-01")
	if err != nil || d.String() != "2100-01-01" {
		t.Fatalf("default: %v %v", d, err)
	}
	d, err = dayParam(apiTestRequest("to=2026-10-25"), "to", "2100-01-01")
	if err != nil || d.String() != "2026-10-25" {
		t.Fatalf("a date: %v %v", d, err)
	}
	for _, q := range []string{"to=2026-10-25T00:00:00Z", "to=25.10.2026", "to=2026-13-01"} {
		_, err := dayParam(apiTestRequest(q), "to", "2100-01-01")
		var ae *apiError
		if !errors.As(err, &ae) || ae.status != http.StatusBadRequest || ae.message != "to must be a date (2006-01-02)" {
			t.Errorf("%q: %v", q, err)
		}
	}
}

// apiTestServer is a server with only the routes a test registers.
func apiTestServer() *Server {
	return &Server{Log: slog.New(slog.NewTextHandler(io.Discard, nil)), mux: http.NewServeMux()}
}

func apiTestGet(t *testing.T, s *Server, path string) (int, map[string]any, http.Header) {
	t.Helper()
	rec := httptest.NewRecorder()
	s.ServeHTTP(rec, httptest.NewRequest("GET", path, nil))
	var body map[string]any
	if rec.Body.Len() > 0 {
		if err := json.Unmarshal(rec.Body.Bytes(), &body); err != nil {
			t.Fatalf("%s: not JSON: %q", path, rec.Body.String())
		}
	}
	return rec.Code, body, rec.Header()
}

func apiTestErrorOf(t *testing.T, body map[string]any) (string, string) {
	t.Helper()
	e, ok := body["error"].(map[string]any)
	if !ok {
		t.Fatalf("no error object: %v", body)
	}
	code, _ := e["code"].(string)
	msg, _ := e["message"].(string)
	return code, msg
}

func TestEveryResponseIsAJSONObject(t *testing.T) {
	s := apiTestServer()
	s.handle("GET /v1/things/{id}", func(r *http.Request) (any, error) {
		switch r.PathValue("id") {
		case "missing":
			return nil, notFound("no thing %s", "missing")
		case "bad":
			return nil, badRequest("limit must be a positive integer")
		case "broken":
			return nil, errors.New("pq: relation \"things\" does not exist")
		}
		return map[string]any{"thing": map[string]string{"id": r.PathValue("id")}}, nil
	})
	code, body, hdr := apiTestGet(t, s, "/v1/things/T-1")
	if code != 200 || hdr.Get("Content-Type") != "application/json" {
		t.Fatalf("%d %s", code, hdr.Get("Content-Type"))
	}
	if th, _ := body["thing"].(map[string]any); th["id"] != "T-1" {
		t.Fatalf("body %v", body)
	}
	code, body, _ = apiTestGet(t, s, "/v1/things/missing")
	if c, m := apiTestErrorOf(t, body); code != 404 || c != "not_found" || m != "no thing missing" {
		t.Errorf("not found: %d %s %s", code, c, m)
	}
	code, body, _ = apiTestGet(t, s, "/v1/things/bad")
	if c, _ := apiTestErrorOf(t, body); code != 400 || c != "bad_request" {
		t.Errorf("bad request: %d %s", code, c)
	}
	// An unexpected error is a 500 that says nothing of the database.
	code, body, _ = apiTestGet(t, s, "/v1/things/broken")
	if c, m := apiTestErrorOf(t, body); code != 500 || c != "internal" || m != "internal error" {
		t.Errorf("internal: %d %s %s", code, c, m)
	}
}

func TestOnlyGETIsServed(t *testing.T) {
	s := apiTestServer()
	s.handle("GET /v1/things", func(*http.Request) (any, error) { return map[string]any{"things": []string{}}, nil })
	rec := httptest.NewRecorder()
	s.ServeHTTP(rec, httptest.NewRequest("POST", "/v1/things", strings.NewReader("{}")))
	if rec.Code != http.StatusMethodNotAllowed {
		t.Fatalf("POST: %d, want 405 (the API is read-only)", rec.Code)
	}
	rec = httptest.NewRecorder()
	s.ServeHTTP(rec, httptest.NewRequest("GET", "/v1/nothing-here", nil))
	if rec.Code != http.StatusNotFound {
		t.Fatalf("an unknown path: %d", rec.Code)
	}
}

// Every route of the server is a GET under /v1/, or the health check.
func TestRoutesAreReadOnly(t *testing.T) {
	s := &Server{Log: slog.New(slog.NewTextHandler(io.Discard, nil)), mux: http.NewServeMux()}
	s.routes()
	for _, path := range []string{"/v1/orders/O-1", "/v1/stores", "/v1/dead-letters", "/v1/finance/exports", "/healthz"} {
		for _, method := range []string{"POST", "PUT", "PATCH", "DELETE"} {
			rec := httptest.NewRecorder()
			s.ServeHTTP(rec, httptest.NewRequest(method, path, nil))
			if rec.Code != http.StatusMethodNotAllowed {
				t.Errorf("%s %s: %d, want 405", method, path, rec.Code)
			}
		}
	}
}
