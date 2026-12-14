package streamctl

// Test harness for streamctl's commands: an in-memory Kafka cluster (consumetest), a read-only
// schema registry serving the Confluent API paths the commands use, and a way to run one command
// line and get its exit code and output. The environment is pointed at both, so the commands read
// them through kafkax and registry.FromEnv exactly as they read the deployed ones.

import (
	"bytes"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"testing"

	"streamyard/pkg/consume/consumetest"
)

const scRepoRoot = "../.."

// scRegistry serves registered schemas: subjects with versions, global ids, compatibility levels.
type scRegistry struct {
	mu       sync.Mutex
	subjects map[string][]int // subject -> ids by version-1
	schemas  map[int]string
	levels   map[string]string
	srv      *httptest.Server
}

func newSCRegistry(t *testing.T) *scRegistry {
	r := &scRegistry{subjects: map[string][]int{}, schemas: map[int]string{}, levels: map[string]string{}}
	r.srv = httptest.NewServer(http.HandlerFunc(r.serve))
	t.Cleanup(r.srv.Close)
	t.Setenv("SR_URL", r.srv.URL)
	t.Setenv("SR_USER", "")
	t.Setenv("SR_PASSWORD", "")
	return r
}

// register adds the next version of a subject under a global id.
func (r *scRegistry) register(subject string, id int, schema string) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.subjects[subject] = append(r.subjects[subject], id)
	r.schemas[id] = schema
}

// registerFile registers schemas/<subject>/v<version>.avsc of the repository under id.
func (r *scRegistry) registerFile(t *testing.T, subject string, version, id int) {
	t.Helper()
	r.register(subject, id, scSchemaFile(t, subject, version))
}

func scSchemaFile(t *testing.T, subject string, version int) string {
	t.Helper()
	data, err := os.ReadFile(filepath.Join(scRepoRoot, "schemas", subject, fmt.Sprintf("v%d.avsc", version)))
	if err != nil {
		t.Fatal(err)
	}
	return string(data)
}

func (r *scRegistry) reply(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/vnd.schemaregistry.v1+json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func (r *scRegistry) notFound(w http.ResponseWriter, code int, msg string) {
	r.reply(w, http.StatusNotFound, map[string]any{"error_code": code, "message": msg})
}

func (r *scRegistry) serve(w http.ResponseWriter, req *http.Request) {
	r.mu.Lock()
	defer r.mu.Unlock()
	if req.Method != http.MethodGet {
		r.reply(w, http.StatusMethodNotAllowed, map[string]any{"error_code": 405, "message": "read-only test registry"})
		return
	}
	parts := strings.Split(strings.Trim(req.URL.EscapedPath(), "/"), "/")
	for i := range parts {
		parts[i], _ = url.PathUnescape(parts[i])
	}
	switch {
	case len(parts) == 1 && parts[0] == "subjects":
		names := make([]string, 0, len(r.subjects))
		for s := range r.subjects {
			names = append(names, s)
		}
		sort.Strings(names)
		r.reply(w, 200, names)
	case len(parts) == 3 && parts[0] == "subjects" && parts[2] == "versions":
		ids, ok := r.subjects[parts[1]]
		if !ok {
			r.notFound(w, 40401, "Subject '"+parts[1]+"' not found.")
			return
		}
		vs := make([]int, len(ids))
		for i := range ids {
			vs[i] = i + 1
		}
		r.reply(w, 200, vs)
	case len(parts) == 4 && parts[0] == "subjects" && parts[2] == "versions":
		ids, ok := r.subjects[parts[1]]
		if !ok {
			r.notFound(w, 40401, "Subject '"+parts[1]+"' not found.")
			return
		}
		v := len(ids)
		if parts[3] != "latest" {
			v, _ = strconv.Atoi(parts[3])
		}
		if v < 1 || v > len(ids) {
			r.notFound(w, 40402, "Version "+parts[3]+" not found.")
			return
		}
		id := ids[v-1]
		r.reply(w, 200, map[string]any{"subject": parts[1], "version": v, "id": id, "schema": r.schemas[id]})
	case len(parts) == 3 && parts[0] == "schemas" && parts[1] == "ids":
		id, _ := strconv.Atoi(parts[2])
		s, ok := r.schemas[id]
		if !ok {
			r.notFound(w, 40403, "Schema "+parts[2]+" not found")
			return
		}
		r.reply(w, 200, map[string]any{"schema": s})
	case len(parts) == 4 && parts[0] == "schemas" && parts[1] == "ids" && parts[3] == "versions":
		id, _ := strconv.Atoi(parts[2])
		var out []map[string]any
		names := make([]string, 0, len(r.subjects))
		for s := range r.subjects {
			names = append(names, s)
		}
		sort.Strings(names)
		for _, s := range names {
			for i, x := range r.subjects[s] {
				if x == id {
					out = append(out, map[string]any{"subject": s, "version": i + 1})
				}
			}
		}
		if len(out) == 0 {
			r.notFound(w, 40403, "Schema "+parts[2]+" not found")
			return
		}
		r.reply(w, 200, out)
	case len(parts) == 2 && parts[0] == "config":
		level, ok := r.levels[parts[1]]
		if !ok {
			r.notFound(w, 40408, "Subject '"+parts[1]+"' does not have subject-level compatibility configured")
			return
		}
		r.reply(w, 200, map[string]any{"compatibilityLevel": level})
	case len(parts) == 1 && parts[0] == "config":
		r.reply(w, 200, map[string]any{"compatibilityLevel": "BACKWARD"})
	default:
		r.notFound(w, 404, "no route "+req.URL.Path)
	}
}

// scEnv is a cluster and a registry with the environment pointed at them, outside any
// namespace, with Postgres pointed at a port nothing listens on (commands that look a detail up
// in the database carry on without it, as they do when it is down).
type scEnv struct {
	*consumetest.Cluster
	reg *scRegistry
}

func newSCEnv(t *testing.T, topics map[string]int32) *scEnv {
	c := consumetest.New(t, topics)
	t.Setenv("PGHOST", "127.0.0.1")
	t.Setenv("PGPORT", "1")
	t.Setenv("PGCONNECT_TIMEOUT", "2")
	t.Setenv("SY_REPO", "")
	return &scEnv{Cluster: c, reg: newSCRegistry(t)}
}

// run runs one streamctl command line against the repository and returns its exit code, standard
// output and standard error.
func scRun(t *testing.T, args ...string) (int, string, string) {
	t.Helper()
	var out, errOut bytes.Buffer
	code := Run(append([]string{"--repo", scRepoRoot}, args...), &out, &errOut)
	return code, out.String(), errOut.String()
}

// scLines splits output into lines without the trailing empty one.
func scLines(s string) []string {
	s = strings.TrimSuffix(s, "\n")
	if s == "" {
		return nil
	}
	return strings.Split(s, "\n")
}
