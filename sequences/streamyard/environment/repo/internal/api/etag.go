package api

// Conditional GET for the resources registered in routes_extra.go. Dashboards poll the same
// lists every few seconds; most polls find nothing new. A resource registered with s.read
// answers like one registered with s.handle (the same JSON, the same error bodies), and also:
//
//   - every 200 carries a weak ETag computed from the body it encodes, and the Cache-Control of
//     its route (cachePolicy below);
//   - a request whose If-None-Match names that tag gets 304 Not Modified and no body (the query
//     still runs: the tag is of the answer, not of the tables, so the API never serves a body it
//     did not just read);
//   - errors carry no ETag and Cache-Control: no-store; a database that is away for a moment
//     (pg.IsTransient: a lost connection, a timeout, too many clients) answers 503 with
//     Retry-After instead of 500, so a dashboard retries rather than reports a fault, and a
//     value Postgres cannot hold (pg.IsDataError) answers 400;
//   - each request is timed (sy_api_request_seconds, by route) and each 5xx counted
//     (sy_api_errors_total, by route: deploy/alerts.yaml's ApiErrors), on the metrics endpoint
//     when the process has one (ADR 0022).
//
// The tag is weak (W/"..."): two answers with the same tag are the same JSON, not necessarily
// the same bytes on the wire (a proxy may compress them).

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net/http"
	"strings"
	"time"

	"streamyard/pkg/metrics"
	"streamyard/pkg/pg"
)

// requestSeconds times the resources registered with s.read, by route pattern.
var requestSeconds = metrics.NewHistogram("api_request_seconds", "Time to answer a read API request, by route.", metrics.DefBuckets)

// cachePolicy is the Cache-Control a route's successful answers carry.
type cachePolicy string

const (
	// noStore: answers about the process itself (readiness, status); never reused.
	noStore cachePolicy = "no-store"
	// revalidate: lists that change as sinks land rows; a client may keep the body but must ask
	// again (with If-None-Match) before using it.
	revalidate cachePolicy = "private, no-cache"
	// settled: resources that change rarely once written (a refund, a dead letter, a finished
	// export run); a client may reuse them for a minute without asking.
	settled cachePolicy = "private, max-age=60"
)

// read registers a GET resource with conditional GET (see the package comment above).
func (s *Server) read(pattern string, cache cachePolicy, h handlerFunc) {
	s.mux.HandleFunc(pattern, func(w http.ResponseWriter, r *http.Request) {
		ctx, cancel := context.WithTimeout(r.Context(), 30*time.Second)
		defer cancel()
		start := time.Now()
		status := s.serveRead(w, r.WithContext(ctx), cache, h)
		requestSeconds.ObserveSince(pattern, start)
		if status >= http.StatusInternalServerError {
			metrics.Inc("api_errors_total", pattern)
		}
		s.Log.Debug("request", "method", r.Method, "path", r.URL.Path, "status", status, "ms", time.Since(start).Milliseconds())
	})
}

func (s *Server) serveRead(w http.ResponseWriter, r *http.Request, cache cachePolicy, h handlerFunc) int {
	body, err := h(r)
	if err != nil {
		var ae *apiError
		switch {
		case errors.As(err, &ae):
		case pg.IsDataError(err):
			// a parameter that passed our checks and that Postgres still cannot read (a date out
			// of its range): the request is at fault, and asking again will not help
			ae = &apiError{http.StatusBadRequest, "bad_request", "a parameter is out of range"}
		case pg.IsTransient(err):
			s.Log.Warn("request failed; database unavailable", "path", r.URL.Path, "err", pg.Describe(err))
			ae = &apiError{http.StatusServiceUnavailable, "unavailable", "the database is unavailable; retry shortly"}
			w.Header().Set("Retry-After", "5")
		default:
			s.Log.Error("request failed", "path", r.URL.Path, "err", pg.Describe(err))
			ae = &apiError{http.StatusInternalServerError, "internal", "internal error"}
		}
		w.Header().Set("Cache-Control", string(noStore))
		writeJSON(w, ae.status, map[string]any{"error": map[string]string{"code": ae.code, "message": ae.message}})
		return ae.status
	}
	data, err := encodeJSON(body)
	if err != nil {
		s.Log.Error("encoding a response", "path", r.URL.Path, "err", err)
		w.Header().Set("Cache-Control", string(noStore))
		writeJSON(w, http.StatusInternalServerError, map[string]any{"error": map[string]string{"code": "internal", "message": "internal error"}})
		return http.StatusInternalServerError
	}
	tag := etagOf(data)
	h2 := w.Header()
	h2.Set("ETag", tag)
	h2.Set("Cache-Control", string(cache))
	h2.Set("Vary", "Accept-Encoding")
	if cache != noStore && etagMatches(r.Header.Values("If-None-Match"), tag) {
		w.WriteHeader(http.StatusNotModified)
		return http.StatusNotModified
	}
	h2.Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(data)
	return http.StatusOK
}

// encodeJSON encodes a body the way handle does (indented, with a trailing newline).
func encodeJSON(body any) ([]byte, error) {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetIndent("", "  ")
	if err := enc.Encode(body); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}

func writeJSON(w http.ResponseWriter, status int, body any) {
	data, err := encodeJSON(body)
	if err != nil {
		data = []byte(`{"error": {"code": "internal", "message": "internal error"}}` + "\n")
		status = http.StatusInternalServerError
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_, _ = w.Write(data)
}

// etagOf is the weak entity tag of an encoded body: the first 16 bytes of its SHA-256.
func etagOf(data []byte) string {
	sum := sha256.Sum256(data)
	return `W/"` + hex.EncodeToString(sum[:16]) + `"`
}

// etagMatches reports whether an If-None-Match field (possibly repeated, each a comma-separated
// list) names tag, by the weak comparison RFC 9110 prescribes for If-None-Match: W/"x" and "x"
// match. "*" matches any current answer. A malformed member is ignored, not an error: a client
// that sends garbage gets the full answer.
func etagMatches(fields []string, tag string) bool {
	want := opaqueTag(tag)
	for _, f := range fields {
		for _, member := range splitTags(f) {
			if member == "*" {
				return true
			}
			if t := opaqueTag(member); t != "" && t == want {
				return true
			}
		}
	}
	return false
}

// opaqueTag strips the weakness indicator and returns the quoted tag, or "" when the member is
// not an entity tag.
func opaqueTag(member string) string {
	m := strings.TrimSpace(member)
	m = strings.TrimPrefix(m, "W/")
	if len(m) < 2 || m[0] != '"' || m[len(m)-1] != '"' || strings.Contains(m[1:len(m)-1], `"`) {
		return ""
	}
	return m
}

// splitTags splits a list of entity tags on the commas between them. Entity tags cannot hold a
// double quote, but they can hold a comma, so the split respects quotes.
func splitTags(field string) []string {
	var out []string
	inQuote := false
	start := 0
	for i := 0; i < len(field); i++ {
		switch field[i] {
		case '"':
			inQuote = !inQuote
		case ',':
			if !inQuote {
				out = append(out, strings.TrimSpace(field[start:i]))
				start = i + 1
			}
		}
	}
	if last := strings.TrimSpace(field[start:]); last != "" {
		out = append(out, last)
	}
	return out
}
