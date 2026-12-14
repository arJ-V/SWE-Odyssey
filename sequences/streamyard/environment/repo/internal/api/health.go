package api

// Readiness and status. /healthz (server.go) answers whether the database answers, and is what
// the platform's proxy and `streamctl up` wait on. Two more:
//
//	GET /readyz      ready to serve: the database answers within 2 s, the directory is loaded and
//	                 the tables the API reads exist. 200 {"status": "ready", "checks": [...]}, or
//	                 503 with the same body and "status": "not_ready".
//	GET /v1/status   what this process is: build, uptime, namespace, the database it reads (server
//	                 version, the newest migration applied, pool use) and the directory's size.
//
// Neither is cached.

import (
	"context"
	"net/http"
	"runtime"
	"runtime/debug"
	"strings"
	"time"

	"streamyard/pkg/topics"
)

// startedAt is when the process loaded this package, close enough to its start for uptime.
var startedAt = time.Now()

// apiTables are the tables the base resources read. A database restored without one of them is
// not one sy-api can serve.
var apiTables = []string{"orders", "order_lines", "refunds", "payments", "stores", "warehouses",
	"store_daily_totals", "dead_letters", "finance_export_runs", "reason_codes"}

// check is one readiness check.
type check struct {
	Name   string `json:"name"`
	OK     bool   `json:"ok"`
	Detail string `json:"detail,omitempty"`
	MS     int64  `json:"ms"`
}

func runCheck(name string, fn func() (string, bool)) check {
	start := time.Now()
	detail, ok := fn()
	return check{Name: name, OK: ok, Detail: detail, MS: time.Since(start).Milliseconds()}
}

func (s *Server) readinessChecks(ctx context.Context) []check {
	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	db := runCheck("database", func() (string, bool) {
		if err := s.Pool.Ping(ctx); err != nil {
			return "unreachable", false
		}
		return "", true
	})
	checks := []check{db}
	checks = append(checks, runCheck("directory", func() (string, bool) {
		if n := len(s.Dir.Stores()); n == 0 {
			return "no stores loaded", false
		}
		return "", true
	}))
	if !db.OK {
		return append(checks, check{Name: "tables", OK: false, Detail: "skipped: no database"})
	}
	return append(checks, runCheck("tables", func() (string, bool) {
		var missing []string
		err := s.Pool.QueryRow(ctx, `SELECT coalesce(array_agg(t), '{}') FROM unnest($1::text[]) AS t WHERE to_regclass(t) IS NULL`, apiTables).Scan(&missing)
		if err != nil {
			return "could not list tables", false
		}
		if len(missing) > 0 {
			return "missing: " + strings.Join(missing, ", "), false
		}
		return "", true
	}))
}

func (s *Server) ready(r *http.Request) (any, error) {
	checks := s.readinessChecks(r.Context())
	for _, c := range checks {
		if !c.OK {
			return nil, &notReady{checks: checks}
		}
	}
	return map[string]any{"status": "ready", "checks": checks}, nil
}

// notReady is the 503 of /readyz. It is an apiError so the body keeps the error shape every
// failure has, with the failing check named in the message.
type notReady struct{ checks []check }

func (e *notReady) Error() string {
	for _, c := range e.checks {
		if !c.OK {
			msg := "not ready: " + c.Name
			if c.Detail != "" {
				msg += " (" + c.Detail + ")"
			}
			return msg
		}
	}
	return "not ready"
}

func (e *notReady) As(target any) bool {
	if p, ok := target.(**apiError); ok {
		*p = &apiError{http.StatusServiceUnavailable, "not_ready", e.Error()}
		return true
	}
	return false
}

// buildInfo is the binary's module version and VCS stamp, when the build recorded them.
type buildInfo struct {
	GoVersion string `json:"go_version"`
	Revision  string `json:"revision,omitempty"`
	Modified  bool   `json:"modified,omitempty"`
	BuiltAt   string `json:"vcs_time,omitempty"`
}

func readBuildInfo() buildInfo {
	b := buildInfo{GoVersion: runtime.Version()}
	info, ok := debug.ReadBuildInfo()
	if !ok {
		return b
	}
	for _, kv := range info.Settings {
		switch kv.Key {
		case "vcs.revision":
			b.Revision = kv.Value
		case "vcs.modified":
			b.Modified = kv.Value == "true"
		case "vcs.time":
			b.BuiltAt = kv.Value
		}
	}
	return b
}

func (s *Server) status(r *http.Request) (any, error) {
	ctx := r.Context()
	now := time.Now()
	db := map[string]any{}
	var version string
	if err := s.Pool.QueryRow(ctx, `SHOW server_version`).Scan(&version); err == nil {
		db["server_version"] = version
	} else {
		db["error"] = "unreachable"
	}
	// schema_migrations is made by deploy's migrate component; a database that never ran it (a bare
	// test schema) has none, and the status says so rather than failing.
	var exists bool
	if err := s.Pool.QueryRow(ctx, `SELECT to_regclass('schema_migrations') IS NOT NULL`).Scan(&exists); err == nil {
		var newest *string
		var applied int64
		if exists {
			if err := s.Pool.QueryRow(ctx, `SELECT max(version), count(*) FROM schema_migrations`).Scan(&newest, &applied); err != nil {
				return nil, err
			}
		}
		db["migrations_applied"] = applied
		db["newest_migration"] = newest
	}
	st := s.Pool.Stat()
	db["pool"] = map[string]any{
		"max": st.MaxConns(), "total": st.TotalConns(), "idle": st.IdleConns(), "acquired": st.AcquiredConns(),
		"acquires": st.AcquireCount(), "empty_acquires": st.EmptyAcquireCount(),
	}
	ns := topics.Namespace()
	return map[string]any{
		"service":    "sy-api",
		"build":      readBuildInfo(),
		"started_at": startedAt.UTC().Format(time.RFC3339),
		"uptime_s":   int64(now.Sub(startedAt).Seconds()),
		"namespace":  ns,
		"database":   db,
		"directory":  map[string]int{"stores": len(s.Dir.Stores()), "warehouses": len(s.Dir.Warehouses())},
	}, nil
}
