package registry_test

import (
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"sort"
	"strconv"
	"strings"
	"sync"
	"testing"

	"github.com/hamba/avro/v2"

	"streamyard/pkg/kafkax"
	"streamyard/pkg/registry"
)

// fakeRegistry is enough of the Confluent schema registry API, as Redpanda's built-in registry
// serves it, for the client and CheckSchemas: global ids in registration order, identical schemas
// sharing an id, per-subject and global compatibility levels checked on registration, soft
// deletes. Refusals use the registry's status codes and error codes.
type fakeRegistry struct {
	t        testing.TB
	mu       sync.Mutex
	user     string
	pass     string
	global   string
	subjects map[string]*fakeSubject
	ids      []string       // schema text by id-1
	byText   map[string]int // canonical form -> id
	requests []string       // "METHOD path" of every request
	srv      *httptest.Server
}

type fakeSubject struct {
	versions []int // ids, version = index+1
	level    string
	deleted  bool
}

func newFakeRegistry(t testing.TB) *fakeRegistry {
	f := &fakeRegistry{t: t, global: "BACKWARD", subjects: map[string]*fakeSubject{}, byText: map[string]int{},
		user: "builder", pass: "s3cret"}
	f.srv = httptest.NewServer(http.HandlerFunc(f.serve))
	t.Cleanup(f.srv.Close)
	return f
}

// client returns a registry client for the fake with its credentials.
func (f *fakeRegistry) client() *registry.Client {
	return registry.New(kafkax.Identity{SRURL: f.srv.URL + "/", SRUser: f.user, SRPass: f.pass})
}

func canonical(t testing.TB, text string) string {
	s, err := avro.ParseWithCache(text, "", &avro.SchemaCache{})
	if err != nil {
		t.Fatalf("fake registry: %v", err)
	}
	return s.String()
}

// seed registers versions directly, bypassing compatibility (as the production seeding does).
func (f *fakeRegistry) seed(subject string, texts ...string) []int {
	f.mu.Lock()
	defer f.mu.Unlock()
	var out []int
	for _, text := range texts {
		out = append(out, f.add(subject, text))
	}
	return out
}

func (f *fakeRegistry) setLevel(subject, level string) {
	f.mu.Lock()
	defer f.mu.Unlock()
	s := f.subject(subject)
	s.level = level
}

func (f *fakeRegistry) subject(name string) *fakeSubject {
	s := f.subjects[name]
	if s == nil {
		s = &fakeSubject{}
		f.subjects[name] = s
	}
	return s
}

func (f *fakeRegistry) add(subject, text string) int {
	c := canonical(f.t, text)
	id, ok := f.byText[c]
	if !ok {
		f.ids = append(f.ids, text)
		id = len(f.ids)
		f.byText[c] = id
	}
	s := f.subject(subject)
	s.deleted = false
	for _, v := range s.versions {
		if v == id {
			return id
		}
	}
	s.versions = append(s.versions, id)
	return id
}

func (f *fakeRegistry) seen() []string {
	f.mu.Lock()
	defer f.mu.Unlock()
	return append([]string(nil), f.requests...)
}

type fakeErr struct {
	Code    int    `json:"error_code"`
	Message string `json:"message"`
}

func (f *fakeRegistry) serve(w http.ResponseWriter, r *http.Request) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.requests = append(f.requests, r.Method+" "+r.URL.Path)
	reply := func(status int, v any) {
		w.Header().Set("Content-Type", "application/vnd.schemaregistry.v1+json")
		w.WriteHeader(status)
		_ = json.NewEncoder(w).Encode(v)
	}
	fail := func(status, code int, format string, args ...any) {
		reply(status, fakeErr{Code: code, Message: fmt.Sprintf(format, args...)})
	}
	if u, p, ok := r.BasicAuth(); !ok || u != f.user || p != f.pass {
		fail(http.StatusUnauthorized, 40101, "Unauthorized")
		return
	}
	var body struct {
		Schema        string `json:"schema"`
		Compatibility string `json:"compatibility"`
	}
	if r.Body != nil && (r.Method == "POST" || r.Method == "PUT") {
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			fail(http.StatusUnprocessableEntity, 42201, "invalid request body")
			return
		}
	}
	parts := strings.Split(strings.Trim(r.URL.EscapedPath(), "/"), "/")
	for i, p := range parts {
		if u, err := url.PathUnescape(p); err == nil {
			parts[i] = u
		}
	}
	live := func(name string) (*fakeSubject, bool) {
		s, ok := f.subjects[name]
		if !ok || s.deleted || len(s.versions) == 0 {
			return nil, false
		}
		return s, true
	}
	levelOf := func(name string) string {
		if s, ok := f.subjects[name]; ok && s.level != "" {
			return s.level
		}
		return f.global
	}
	versionOut := func(name string, s *fakeSubject, v int) map[string]any {
		id := s.versions[v-1]
		return map[string]any{"subject": name, "version": v, "id": id, "schema": f.ids[id-1]}
	}
	switch {
	case r.Method == "GET" && len(parts) == 1 && parts[0] == "subjects":
		var names []string
		for name := range f.subjects {
			if _, ok := live(name); ok {
				names = append(names, name)
			}
		}
		sort.Strings(names)
		reply(200, names)
	case len(parts) >= 2 && parts[0] == "subjects":
		name := parts[1]
		switch {
		case r.Method == "GET" && len(parts) == 3 && parts[2] == "versions":
			s, ok := live(name)
			if !ok {
				fail(404, 40401, "Subject '%s' not found.", name)
				return
			}
			vs := make([]int, len(s.versions))
			for i := range vs {
				vs[i] = i + 1
			}
			reply(200, vs)
		case r.Method == "GET" && len(parts) == 4 && parts[2] == "versions":
			s, ok := live(name)
			if !ok {
				fail(404, 40401, "Subject '%s' not found.", name)
				return
			}
			v := len(s.versions)
			if parts[3] != "latest" {
				n, err := strconv.Atoi(parts[3])
				if err != nil || n < 1 || n > len(s.versions) {
					fail(404, 40402, "Version %s not found.", parts[3])
					return
				}
				v = n
			}
			reply(200, versionOut(name, s, v))
		case r.Method == "POST" && len(parts) == 3 && parts[2] == "versions":
			if s, ok := live(name); ok {
				if msgs := f.incompatible(levelOf(name), s, body.Schema); len(msgs) > 0 {
					fail(409, 409, "Schema being registered is incompatible with an earlier schema for subject \"%s\": %s", name, strings.Join(msgs, "; "))
					return
				}
			}
			reply(200, map[string]int{"id": f.add(name, body.Schema)})
		case r.Method == "POST" && len(parts) == 2:
			s, ok := live(name)
			if !ok {
				fail(404, 40401, "Subject '%s' not found.", name)
				return
			}
			want := canonical(f.t, body.Schema)
			for i, id := range s.versions {
				if canonical(f.t, f.ids[id-1]) == want {
					reply(200, versionOut(name, s, i+1))
					return
				}
			}
			fail(404, 40403, "Schema not found")
		case r.Method == "DELETE" && len(parts) == 2:
			s, ok := live(name)
			if !ok {
				fail(404, 40401, "Subject '%s' not found.", name)
				return
			}
			s.deleted = true
			vs := make([]int, len(s.versions))
			for i := range vs {
				vs[i] = i + 1
			}
			reply(200, vs)
		default:
			fail(404, 404, "no route %s %s", r.Method, r.URL.Path)
		}
	case r.Method == "GET" && len(parts) >= 3 && parts[0] == "schemas" && parts[1] == "ids":
		id, err := strconv.Atoi(parts[2])
		if err != nil || id < 1 || id > len(f.ids) {
			fail(404, 40403, "Schema %s not found", parts[2])
			return
		}
		if len(parts) == 3 {
			reply(200, map[string]string{"schema": f.ids[id-1]})
			return
		}
		var out []map[string]any
		names := make([]string, 0, len(f.subjects))
		for name := range f.subjects {
			names = append(names, name)
		}
		sort.Strings(names)
		for _, name := range names {
			for i, vid := range f.subjects[name].versions {
				if vid == id && !f.subjects[name].deleted {
					out = append(out, map[string]any{"subject": name, "version": i + 1})
				}
			}
		}
		reply(200, out)
	case r.Method == "GET" && len(parts) == 1 && parts[0] == "config":
		reply(200, map[string]string{"compatibilityLevel": f.global})
	case r.Method == "GET" && len(parts) == 2 && parts[0] == "config":
		s, ok := f.subjects[parts[1]]
		if (!ok || s.level == "") && r.URL.Query().Get("defaultToGlobal") != "true" {
			fail(404, 40408, "Subject '%s' does not have subject-level compatibility configured", parts[1])
			return
		}
		reply(200, map[string]string{"compatibilityLevel": levelOf(parts[1])})
	case r.Method == "PUT" && len(parts) == 2 && parts[0] == "config":
		f.subject(parts[1]).level = body.Compatibility
		reply(200, map[string]string{"compatibility": body.Compatibility})
	case r.Method == "POST" && len(parts) == 5 && parts[0] == "compatibility" && parts[4] == "latest":
		s, ok := live(parts[2])
		if !ok {
			fail(404, 40401, "Subject '%s' not found.", parts[2])
			return
		}
		msgs := f.incompatible(levelOf(parts[2]), s, body.Schema)
		reply(200, map[string]any{"is_compatible": len(msgs) == 0, "messages": msgs})
	default:
		fail(404, 404, "no route %s %s", r.Method, r.URL.Path)
	}
}

// incompatible checks a new schema against a subject's latest version (all of them for the
// transitive levels) and returns the reasons it fails.
func (f *fakeRegistry) incompatible(level string, s *fakeSubject, text string) []string {
	next, err := avro.ParseWithCache(text, "", &avro.SchemaCache{})
	if err != nil {
		return []string{"invalid schema: " + err.Error()}
	}
	against := s.versions[len(s.versions)-1:]
	if strings.HasSuffix(level, "_TRANSITIVE") {
		against = s.versions
	}
	var msgs []string
	for _, id := range against {
		prev, err := avro.ParseWithCache(f.ids[id-1], "", &avro.SchemaCache{})
		if err != nil {
			return []string{err.Error()}
		}
		check := func(reader, writer avro.Schema, dir string) {
			if err := avro.NewSchemaCompatibility().Compatible(reader, writer); err != nil {
				msgs = append(msgs, fmt.Sprintf("%s: %v", dir, err))
			}
		}
		switch strings.TrimSuffix(level, "_TRANSITIVE") {
		case "BACKWARD":
			check(next, prev, "the new schema cannot read the old one")
		case "FORWARD":
			check(prev, next, "the old schema cannot read the new one")
		case "FULL":
			check(next, prev, "the new schema cannot read the old one")
			check(prev, next, "the old schema cannot read the new one")
		}
	}
	return msgs
}
