package portal

import (
	"encoding/json"
	"fmt"
	"net/http"
	"strconv"
	"time"
)

// Problem is an error answer (RFC 9457, application/problem+json).
type Problem struct {
	Status int    `json:"status"`
	Title  string `json:"title"`
	Detail string `json:"detail,omitempty"`
	// Field names the request field the problem is about, for the dashboard's forms.
	Field string `json:"field,omitempty"`
}

func (p *Problem) Error() string {
	if p.Field != "" {
		return fmt.Sprintf("%d %s: %s: %s", p.Status, p.Title, p.Field, p.Detail)
	}
	return fmt.Sprintf("%d %s: %s", p.Status, p.Title, p.Detail)
}

// invalid is a 422 about one field.
func invalid(field, format string, args ...any) *Problem {
	return &Problem{Status: http.StatusUnprocessableEntity, Title: "invalid", Field: field,
		Detail: fmt.Sprintf(format, args...)}
}

// notFound is a 404 for an object of the tenant's that does not exist (or is another tenant's:
// the portal never says which).
func notFound(kind, id string) *Problem {
	return &Problem{Status: http.StatusNotFound, Title: "not found", Detail: fmt.Sprintf("no %s %s", kind, id)}
}

func conflict(format string, args ...any) *Problem {
	return &Problem{Status: http.StatusConflict, Title: "conflict", Detail: fmt.Sprintf(format, args...)}
}

func writeProblem(w http.ResponseWriter, p *Problem) {
	w.Header().Set("Content-Type", "application/problem+json")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(p.Status)
	_ = json.NewEncoder(w).Encode(p)
}

func retryAfterHeader(d time.Duration) string {
	secs := int(d.Seconds() + 0.999)
	if secs < 1 {
		secs = 1
	}
	return strconv.Itoa(secs)
}
