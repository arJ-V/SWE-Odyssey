package portal

import (
	"encoding/base64"
	"encoding/json"
	"net/http"
	"strconv"
	"time"
)

// Paging: a list answers with next_cursor, an opaque token the dashboard sends back as ?cursor= to
// get the next page. Inside it is where the page ended (an id, or a time and an id for lists sorted
// by time); clients must not build or read one.

type cursor struct {
	After string    `json:"a,omitempty"`
	At    time.Time `json:"t,omitempty"`
}

func (c cursor) encode() string {
	raw, _ := json.Marshal(c)
	return base64.RawURLEncoding.EncodeToString(raw)
}

func decodeCursor(s string) (cursor, error) {
	var c cursor
	if s == "" {
		return c, nil
	}
	raw, err := base64.RawURLEncoding.DecodeString(s)
	if err != nil || json.Unmarshal(raw, &c) != nil {
		return cursor{}, invalid("cursor", "not a cursor this API returned")
	}
	return c, nil
}

// pageParams reads ?limit= (1-100, default 25) and ?cursor=.
func pageParams(r *http.Request) (int, cursor, error) {
	limit := 25
	if v := r.URL.Query().Get("limit"); v != "" {
		n, err := strconv.Atoi(v)
		if err != nil || n < 1 || n > 100 {
			return 0, cursor{}, invalid("limit", "a number from 1 to 100")
		}
		limit = n
	}
	c, err := decodeCursor(r.URL.Query().Get("cursor"))
	return limit, c, err
}

// page is a list answer.
type page[T any] struct {
	Items      []T    `json:"items"`
	NextCursor string `json:"next_cursor,omitempty"`
}
