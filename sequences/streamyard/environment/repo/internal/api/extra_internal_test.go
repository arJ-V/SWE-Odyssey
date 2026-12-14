package api

// The conventions of the newer resources that need no database: cursors and their refusals,
// windows, ETags and conditional GET, readiness errors, path parameters, and the route table
// itself (every route documented, none conflicting).

import (
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"strings"
	"testing"
	"time"

	"streamyard/pkg/eventtime"
	"streamyard/pkg/stores"
)

func apiTestPage(t *testing.T, list, query string) (page, error) {
	t.Helper()
	return pageParams(httptest.NewRequest("GET", "/v1/x?"+query, nil), list)
}

func TestCursorRoundTrip(t *testing.T) {
	at := time.Date(2026, 6, 9, 12, 0, 0, 0, time.UTC)
	p, err := apiTestPage(t, "orders", "store=207&limit=2")
	if err != nil {
		t.Fatal(err)
	}
	if p.limit != 2 || p.after != nil || p.fetch() != 3 {
		t.Fatalf("first page %+v", p)
	}
	n, next := p.next(3, func(i int) cursor {
		return cursor{At: at.Add(-time.Duration(i) * time.Minute), Key: []string{"O-40610", "O-40609", "O-40608"}[i]}
	})
	if n != 2 || next == nil {
		t.Fatalf("three rows for a page of two: n=%d next=%v", n, next)
	}
	// The cursor holds the last row of the page (the second), and is accepted with the same
	// filters in another order, with another limit and with an empty extra parameter.
	p2, err := apiTestPage(t, "orders", "limit=5&status=&store=207&cursor="+url.QueryEscape(*next))
	if err != nil {
		t.Fatal(err)
	}
	if p2.after == nil || !p2.after.At.Equal(at.Add(-time.Minute)) || p2.after.Key != "O-40609" || p2.limit != 5 {
		t.Fatalf("second page %+v %+v", p2, p2.after)
	}
	if n, next := p2.next(5, func(int) cursor { return cursor{} }); n != 5 || next != nil {
		t.Fatalf("rows that fit: n=%d next=%v", n, next)
	}
}

func TestCursorRefusals(t *testing.T) {
	p, _ := apiTestPage(t, "orders", "store=207&limit=1")
	_, next := p.next(2, func(int) cursor { return cursor{At: time.Unix(0, 0).UTC(), Key: "O-40601"} })
	for _, tc := range []struct{ list, query, want string }{
		{"orders", "store=212&cursor=" + *next, "other filters"},
		{"orders", "cursor=" + *next, "other filters"},
		{"refunds", "store=207&cursor=" + *next, "another list"},
		{"orders", "store=207&cursor=not-a-cursor", "not a cursor"},
		{"orders", "store=207&cursor=" + encodeCursor(cursor{}), "not a cursor"},
		{"orders", "store=207&cursor=eyJ4IjoxfQ", "not a cursor"}, // {"x":1}
	} {
		_, err := apiTestPage(t, tc.list, tc.query)
		var ae *apiError
		if !errors.As(err, &ae) || ae.status != http.StatusBadRequest || !strings.Contains(ae.message, tc.want) {
			t.Errorf("%s %s: %v, want a 400 saying %q", tc.list, tc.query, err, tc.want)
		}
	}
	if _, err := apiTestPage(t, "orders", "limit=0"); err == nil {
		t.Error("limit=0 accepted")
	}
}

func TestFilterFingerprint(t *testing.T) {
	fp := func(q string) string {
		v, err := url.ParseQuery(q)
		if err != nil {
			t.Fatal(err)
		}
		return filterFingerprint(v)
	}
	same := [][2]string{
		{"store=207&status=placed", "status=placed&store=207"},
		{"store=207", "store=207&limit=10&cursor=abc"},
		{"store=207", "store=207&sku="},
		{"", "limit=3"},
	}
	for _, s := range same {
		if fp(s[0]) != fp(s[1]) {
			t.Errorf("%q and %q differ", s[0], s[1])
		}
	}
	differ := [][2]string{
		{"store=207", "store=212"},
		{"store=207", "customer=207"},
		{"sku=A&sku=B", "sku=B&sku=A"},
		{"a=bc", "ab=c"},
	}
	for _, d := range differ {
		if fp(d[0]) == fp(d[1]) {
			t.Errorf("%q and %q are the same filter", d[0], d[1])
		}
	}
}

func TestWindow(t *testing.T) {
	now := time.Date(2026, 6, 9, 12, 0, 0, 0, time.UTC)
	day := 24 * time.Hour
	win := func(q string) (time.Time, time.Time, error) {
		return window(httptest.NewRequest("GET", "/v1/x?"+q, nil), now, day, 31*day)
	}
	for _, tc := range []struct {
		query    string
		from, to time.Time
	}{
		{"", now.Add(-day), now},
		{"from=2026-06-01", time.Date(2026, 6, 1, 0, 0, 0, 0, time.UTC), time.Date(2026, 6, 2, 0, 0, 0, 0, time.UTC)},
		{"to=2026-06-01T06:00:00Z", time.Date(2026, 5, 31, 6, 0, 0, 0, time.UTC), time.Date(2026, 6, 1, 6, 0, 0, 0, time.UTC)},
		{"from=2026-05-10&to=2026-06-10", time.Date(2026, 5, 10, 0, 0, 0, 0, time.UTC), time.Date(2026, 6, 10, 0, 0, 0, 0, time.UTC)},
		{"from=2026-06-01T10:00:00%2B02:00&to=2026-06-01T09:00:00Z", time.Date(2026, 6, 1, 8, 0, 0, 0, time.UTC), time.Date(2026, 6, 1, 9, 0, 0, 0, time.UTC)},
	} {
		from, to, err := win(tc.query)
		if err != nil || !from.Equal(tc.from) || !to.Equal(tc.to) {
			t.Errorf("%q: %s %s %v, want %s %s", tc.query, from, to, err, tc.from, tc.to)
		}
	}
	for q, want := range map[string]string{
		"from=2026-06-02&to=2026-06-01": "after from",
		"from=2026-06-01&to=2026-06-01": "after from",
		"from=2026-01-01&to=2026-06-01": "longer than 31 days",
		"from=yesterday":                "RFC 3339",
	} {
		if _, _, err := win(q); err == nil || !strings.Contains(err.Error(), want) {
			t.Errorf("%q: %v, want %q", q, err, want)
		}
	}
	if got := humanDuration(day); got != "1 day" {
		t.Errorf("humanDuration(day) = %q", got)
	}
	if got := humanDuration(90 * time.Minute); got != "1h30m0s" {
		t.Errorf("humanDuration(90m) = %q", got)
	}
}

func TestETagMatches(t *testing.T) {
	tag := etagOf([]byte(`{"a": 1}` + "\n"))
	if !strings.HasPrefix(tag, `W/"`) || len(tag) != 3+32+1 {
		t.Fatalf("tag %s", tag)
	}
	strong := strings.TrimPrefix(tag, "W/")
	for _, tc := range []struct {
		fields []string
		want   bool
	}{
		{nil, false},
		{[]string{tag}, true},
		{[]string{strong}, true}, // weak comparison
		{[]string{`"other", ` + tag}, true},
		{[]string{`"other"`, tag}, true},
		{[]string{`"a,b", ` + strong}, true},
		{[]string{"*"}, true},
		{[]string{`"other"`}, false},
		{[]string{strings.Trim(strong, `"`)}, false}, // unquoted: not an entity tag
		{[]string{`W/` + strong[:10]}, false},
		{[]string{""}, false},
	} {
		if got := etagMatches(tc.fields, tag); got != tc.want {
			t.Errorf("If-None-Match %q: %v, want %v", tc.fields, got, tc.want)
		}
	}
	if got := splitTags(` "a" , W/"b,c",, "d" `); strings.Join(got, "|") != `"a"|W/"b,c"||"d"` {
		t.Errorf("splitTags: %q", got)
	}
}

func apiTestBareServer() *Server {
	return &Server{Log: slog.New(slog.NewTextHandler(io.Discard, nil)), mux: http.NewServeMux()}
}

func TestConditionalGET(t *testing.T) {
	s := apiTestBareServer()
	calls := 0
	body := map[string]any{"rows": []int{1, 2}}
	s.read("GET /cached", revalidate, func(*http.Request) (any, error) { calls++; return body, nil })
	s.read("GET /live", noStore, func(*http.Request) (any, error) { return body, nil })
	s.read("GET /missing", settled, func(*http.Request) (any, error) { return nil, notFound("no such thing") })
	s.read("GET /broken", settled, func(*http.Request) (any, error) { return nil, errors.New("connection reset") })
	s.read("GET /unencodable", settled, func(*http.Request) (any, error) { return map[string]any{"f": func() {}}, nil })

	do := func(path string, header ...string) *httptest.ResponseRecorder {
		req := httptest.NewRequest("GET", path, nil)
		for i := 0; i+1 < len(header); i += 2 {
			req.Header.Add(header[i], header[i+1])
		}
		rec := httptest.NewRecorder()
		s.mux.ServeHTTP(rec, req)
		return rec
	}
	first := do("/cached")
	tag := first.Header().Get("ETag")
	if first.Code != 200 || tag == "" || first.Header().Get("Cache-Control") != string(revalidate) ||
		first.Header().Get("Content-Type") != "application/json" {
		t.Fatalf("first answer: %d %v", first.Code, first.Header())
	}
	want, _ := encodeJSON(body)
	if first.Body.String() != string(want) {
		t.Fatalf("body %q, want what handle writes: %q", first.Body.String(), want)
	}
	again := do("/cached", "If-None-Match", tag)
	if again.Code != http.StatusNotModified || again.Body.Len() != 0 || again.Header().Get("ETag") != tag {
		t.Fatalf("revalidation: %d %q %v", again.Code, again.Body.String(), again.Header())
	}
	if calls != 2 {
		t.Fatalf("the handler ran %d times; a revalidation must still read", calls)
	}
	body["rows"] = []int{1, 2, 3}
	if changed := do("/cached", "If-None-Match", tag); changed.Code != 200 || changed.Header().Get("ETag") == tag {
		t.Fatalf("a changed body: %d, tag %s", changed.Code, changed.Header().Get("ETag"))
	}
	if live := do("/live", "If-None-Match", "*"); live.Code != 200 || live.Header().Get("Cache-Control") != "no-store" {
		t.Fatalf("no-store route: %d %v", live.Code, live.Header())
	}
	for path, wantStatus := range map[string]int{"/missing": 404, "/broken": 500, "/unencodable": 500} {
		rec := do(path, "If-None-Match", "*")
		var e struct {
			Error struct{ Code, Message string } `json:"error"`
		}
		if err := json.Unmarshal(rec.Body.Bytes(), &e); err != nil || rec.Code != wantStatus {
			t.Fatalf("%s: %d %s", path, rec.Code, rec.Body.String())
		}
		if rec.Header().Get("ETag") != "" || rec.Header().Get("Cache-Control") != "no-store" {
			t.Errorf("%s: an error with caching headers: %v", path, rec.Header())
		}
		if wantStatus == 500 && (e.Error.Code != "internal" || strings.Contains(e.Error.Message, "connection")) {
			t.Errorf("%s: an internal error leaks its cause: %+v", path, e)
		}
	}
}

func TestNotReadyIsA503(t *testing.T) {
	err := error(&notReady{checks: []check{{Name: "database", OK: true}, {Name: "tables", OK: false, Detail: "missing: refunds"}}})
	var ae *apiError
	if !errors.As(err, &ae) || ae.status != http.StatusServiceUnavailable || ae.code != "not_ready" ||
		ae.message != "not ready: tables (missing: refunds)" {
		t.Fatalf("%v -> %+v", err, ae)
	}
}

func TestLetterPosition(t *testing.T) {
	req := func(topic, p, o string) *http.Request {
		r := httptest.NewRequest("GET", "/v1/dead-letters/x/y/z", nil)
		r.SetPathValue("topic", topic)
		r.SetPathValue("partition", p)
		r.SetPathValue("offset", o)
		return r
	}
	topic, p, o, err := letterPosition(req("dlq.example-sink", "2", "37"))
	if err != nil || topic != "dlq.example-sink" || p != 2 || o != 37 {
		t.Fatalf("%s %d %d %v", topic, p, o, err)
	}
	for _, bad := range [][3]string{
		{"example.v1", "0", "0"}, {"dlq.example-sink", "-1", "0"}, {"dlq.example-sink", "0", "x"},
		{"dlq.example-sink", "99999999999", "0"},
	} {
		if _, _, _, err := letterPosition(req(bad[0], bad[1], bad[2])); err == nil {
			t.Errorf("%v accepted", bad)
		}
	}
}

func TestOpenOn(t *testing.T) {
	closed := time.Date(2026, 3, 1, 0, 0, 0, 0, time.UTC)
	st := stores.Store{ID: "221", OpenedOn: time.Date(2025, 9, 15, 0, 0, 0, 0, time.UTC), ClosedOn: &closed}
	for day, want := range map[string]bool{
		"2025-09-14": false, "2025-09-15": true, "2026-02-28": true, "2026-03-01": false, "2026-06-01": false,
	} {
		d, _ := eventtime.ParseDay(day)
		if got := openOn(st, d); got != want {
			t.Errorf("%s: %v, want %v", day, got, want)
		}
	}
	st.ClosedOn = nil
	if d, _ := eventtime.ParseDay("2030-01-01"); !openOn(st, d) {
		t.Error("a store with no closing date is open")
	}
}

func TestFilterTokens(t *testing.T) {
	for v, want := range map[string]bool{
		"HOME_DELIVERY": true, "STANDARD": true, "X": true, "CLICK_AND_COLLECT_2": true,
		"home_delivery": false, "": false, "_X": false, "A B": false, "A;DROP": false, strings.Repeat("A", 50): false,
	} {
		if token.MatchString(v) != want {
			t.Errorf("token %q: %v", v, !want)
		}
	}
	for v, want := range map[string]bool{"EUR": true, "GBP": true, "eur": false, "EURO": false, "E1R": false} {
		if isCurrency(v) != want {
			t.Errorf("isCurrency(%q) = %v", v, !want)
		}
	}
}

// New registers the first release's routes and these; net/http panics on two patterns it cannot
// order, so building a server is the conflict check (it runs at every release's routes).
func TestNewRegistersEveryRoute(t *testing.T) {
	s := New(nil, nil, slog.New(slog.NewTextHandler(io.Discard, nil)))
	for _, rt := range s.extraRoutes() {
		path := strings.NewReplacer("{id}", "X-40601", "{day}", "2026-06-09", "{topic}", "dlq.example-sink",
			"{partition}", "0", "{offset}", "1", "{run}", "7").Replace(strings.TrimPrefix(rt.pattern, "GET "))
		req := httptest.NewRequest("GET", path, nil)
		if _, pattern := s.mux.Handler(req); pattern != rt.pattern {
			t.Errorf("GET %s is served by %q, want %q", path, pattern, rt.pattern)
		}
	}
}

// Every newer route is documented in docs/api.md, in a heading or a code span that starts with its
// method and path.
func TestExtraRoutesAreDocumented(t *testing.T) {
	doc, err := os.ReadFile("../../docs/api.md")
	if err != nil {
		t.Fatal(err)
	}
	for _, rt := range (&Server{}).extraRoutes() {
		if !strings.Contains(string(doc), "`"+rt.pattern) {
			t.Errorf("docs/api.md does not document %s", rt.pattern)
		}
	}
}
