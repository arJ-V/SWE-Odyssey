package api

// Cursors for the lists in routes_extra.go. The base resources take ?limit= and return the first
// page only (ADR 0010: default 100, at most 1000). The newer lists take the same ?limit= with
// the same cap, and add ?cursor=: each page that has more after it carries "next_cursor", which
// the client passes back unchanged to get the next page. A page without more carries
// "next_cursor": null.
//
// Cursors are keyset positions, not offsets: a cursor holds the sort key of the last row of the
// page (a time and a tie-breaking key or sequence number), and the next page starts strictly
// after it. Rows landed while a client walks the list never shift the pages it has not read yet;
// rows that land behind the cursor are not seen until the client starts again from the top.
//
// A cursor belongs to one list and one filter. It records the route and a fingerprint of the
// query's filter parameters (everything except limit and cursor); passing it to another list or
// with other filters is a 400, not a silently different page. Cursors are opaque to clients:
// base64url of a small JSON object, unsigned (they carry nothing a client could not ask for).

import (
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"net/url"
	"sort"
	"strconv"
	"strings"
	"time"
)

// cursor is a position in a list.
type cursor struct {
	List   string    `json:"l"`
	Filter string    `json:"f"`
	At     time.Time `json:"t,omitempty"`
	Key    string    `json:"k,omitempty"`
	Seq    int64     `json:"n,omitempty"`
}

// page is the paging state of one request.
type page struct {
	list   string
	filter string
	limit  int
	after  *cursor // nil on the first page
}

// pageParams reads ?limit= (as limit does) and ?cursor= for the list named list.
func pageParams(r *http.Request, list string) (page, error) {
	n, err := limit(r)
	if err != nil {
		return page{}, err
	}
	p := page{list: list, filter: filterFingerprint(r.URL.Query()), limit: n}
	raw := strings.TrimSpace(r.URL.Query().Get("cursor"))
	if raw == "" {
		return p, nil
	}
	c, err := decodeCursor(raw)
	if err != nil {
		return page{}, badRequest("cursor is not a cursor this API issued")
	}
	if c.List != list {
		return page{}, badRequest("cursor belongs to another list (%s)", c.List)
	}
	if c.Filter != p.filter {
		return page{}, badRequest("cursor belongs to the same list with other filters: pass the filters of the first page")
	}
	p.after = &c
	return p, nil
}

// fetch is the number of rows to ask the database for: one more than the page, to learn whether
// another page follows.
func (p page) fetch() int { return p.limit + 1 }

// next trims rows to the page and returns the cursor after its last row, or nil when the rows fit
// (no page follows). key gives the sort key of row i.
func (p page) next(n int, key func(i int) cursor) (int, *string) {
	if n <= p.limit {
		return n, nil
	}
	c := key(p.limit - 1)
	c.List, c.Filter = p.list, p.filter
	s := encodeCursor(c)
	return p.limit, &s
}

func encodeCursor(c cursor) string {
	data, _ := json.Marshal(c)
	return base64.RawURLEncoding.EncodeToString(data)
}

func decodeCursor(s string) (cursor, error) {
	var c cursor
	data, err := base64.RawURLEncoding.DecodeString(s)
	if err != nil {
		return c, err
	}
	dec := json.NewDecoder(strings.NewReader(string(data)))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&c); err != nil {
		return c, err
	}
	if c.List == "" {
		return c, errNoList
	}
	return c, nil
}

type cursorError string

func (e cursorError) Error() string { return string(e) }

const errNoList = cursorError("cursor names no list")

// filterFingerprint is a short hash of a query's filter parameters: every parameter except limit
// and cursor, names sorted, values in the order given, empty values dropped (so ?store= and no
// store are the same filter).
func filterFingerprint(q url.Values) string {
	names := make([]string, 0, len(q))
	for name := range q {
		if name == "limit" || name == "cursor" {
			continue
		}
		names = append(names, name)
	}
	sort.Strings(names)
	h := sha256.New()
	for _, name := range names {
		for _, v := range q[name] {
			if v = strings.TrimSpace(v); v == "" {
				continue
			}
			h.Write([]byte(name))
			h.Write([]byte{0})
			h.Write([]byte(v))
			h.Write([]byte{0})
		}
	}
	return hex.EncodeToString(h.Sum(nil)[:8])
}

// pageBody is the JSON of one page: the rows under key, the limit applied and the cursor of the
// next page (null on the last).
func pageBody(key string, rows any, p page, next *string, extra map[string]any) map[string]any {
	out := map[string]any{key: rows, "limit": p.limit, "next_cursor": next}
	for k, v := range extra {
		out[k] = v
	}
	return out
}

// window reads ?from= and ?to= (RFC 3339 times or dates, as timeParam does) for a list over
// time. Without either the window is the span def ending now; with one, the window extends from
// it by def. A window may not be longer than max or end before it starts.
func window(r *http.Request, now time.Time, def, max time.Duration) (time.Time, time.Time, error) {
	q := r.URL.Query()
	hasFrom, hasTo := strings.TrimSpace(q.Get("from")) != "", strings.TrimSpace(q.Get("to")) != ""
	var from, to time.Time
	var err error
	switch {
	case !hasFrom && !hasTo:
		to = now.UTC()
		from = to.Add(-def)
	case hasFrom && !hasTo:
		if from, err = timeParam(r, "from", time.Time{}); err != nil {
			return from, to, err
		}
		to = from.Add(def)
	case !hasFrom && hasTo:
		if to, err = timeParam(r, "to", time.Time{}); err != nil {
			return from, to, err
		}
		from = to.Add(-def)
	default:
		if from, err = timeParam(r, "from", time.Time{}); err != nil {
			return from, to, err
		}
		if to, err = timeParam(r, "to", time.Time{}); err != nil {
			return from, to, err
		}
	}
	if !to.After(from) {
		return from, to, badRequest("to must be after from")
	}
	if to.Sub(from) > max {
		return from, to, badRequest("the window from %s to %s is longer than %s: narrow it, or page through shorter windows",
			from.Format(time.RFC3339), to.Format(time.RFC3339), humanDuration(max))
	}
	return from, to, nil
}

// humanDuration writes a whole number of days or hours.
func humanDuration(d time.Duration) string {
	if d%(24*time.Hour) == 0 {
		n := int(d / (24 * time.Hour))
		if n == 1 {
			return "1 day"
		}
		return strconv.Itoa(n) + " days"
	}
	return d.String()
}
