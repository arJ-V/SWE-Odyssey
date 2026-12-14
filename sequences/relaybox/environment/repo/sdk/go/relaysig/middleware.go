package relaysig

import (
	"bytes"
	"io"
	"net/http"
	"time"
)

// MaxBody is the largest body Middleware reads; a larger request is refused with 413 before
// verification.
const MaxBody = 1 << 20

// Middleware verifies every request's signature before next sees it. Verified requests reach next
// with the body readable again; others get 401 with the reason. now is the receiver's clock
// (time.Now in a receiver).
func Middleware(secrets []string, now func() time.Time, next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, err := io.ReadAll(io.LimitReader(r.Body, MaxBody+1))
		if err != nil {
			http.Error(w, "relaysig: reading the body: "+err.Error(), http.StatusBadRequest)
			return
		}
		if len(body) > MaxBody {
			http.Error(w, "relaysig: body too large", http.StatusRequestEntityTooLarge)
			return
		}
		if err := Verify(r.Header, body, secrets, now()); err != nil {
			http.Error(w, err.Error(), http.StatusUnauthorized)
			return
		}
		r.Body = io.NopCloser(bytes.NewReader(body))
		next.ServeHTTP(w, r)
	})
}
