package delivery

import (
	"context"
	"errors"
	"net"
	"net/http"
	"os"
)

// Class is the outcome class of one attempt. The retry scheduler (internal/worker) and the
// breaker (internal/breaker) both decide on it (ADR 0004, ADR 0006).
type Class string

const (
	OK             Class = "ok"              // 2xx
	ClientError    Class = "client_error"    // 4xx other than 408 and 429: permanent
	RateLimited    Class = "rate_limited"    // 429
	ServerError    Class = "server_error"    // 5xx
	TransportError Class = "transport_error" // no response: refused, reset, dropped
	Timeout        Class = "timeout"         // 408, or no response within the HTTP timeout
)

// Outcome is a classified result.
type Outcome struct {
	Class  Class
	Status int
	Err    string
}

// Classify turns a result into an outcome.
func Classify(r Result) Outcome {
	if r.Err != nil {
		out := Outcome{Class: TransportError, Err: r.Err.Error()}
		var netErr net.Error
		if errors.Is(r.Err, context.DeadlineExceeded) || errors.Is(r.Err, os.ErrDeadlineExceeded) ||
			(errors.As(r.Err, &netErr) && netErr.Timeout()) {
			out.Class = Timeout
		}
		return out
	}
	out := Outcome{Status: r.Status}
	switch {
	case r.Status >= 200 && r.Status < 300:
		out.Class = OK
	case r.Status == http.StatusRequestTimeout:
		out.Class = Timeout
	case r.Status == http.StatusTooManyRequests:
		out.Class = RateLimited
	case r.Status >= 400 && r.Status < 500:
		out.Class = ClientError
	default:
		out.Class = ServerError
	}
	return out
}

// Permanent reports whether retrying cannot help: the receiver refused the request itself.
func (o Outcome) Permanent() bool { return o.Class == ClientError }

// CountsAgainst reports whether the outcome counts against an endpoint whose breaker trips on the
// classes in tripOn (breaker.TripOnFor: the machine's trip_on, or the endpoint's policy).
func (o Outcome) CountsAgainst(tripOn map[string]bool) bool {
	return tripOn[string(o.Class)]
}

// KnownClass reports whether c names an outcome class.
func KnownClass(c string) bool {
	switch Class(c) {
	case OK, ClientError, RateLimited, ServerError, TransportError, Timeout:
		return true
	}
	return false
}
