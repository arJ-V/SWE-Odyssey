package registry_test

import (
	"bytes"
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"streamyard/pkg/kafkax"
	"streamyard/pkg/registry"
)

// The registry client and the two checks deploy runs (ADR 0001): check-schemas registers the
// owned subjects' missing versions in order and refuses any disagreement with the registry;
// check-schemas --reader resolves each reader of another team's topic against every registered
// writer version. Run against fakeRegistry (fake_test.go). The subjects are this file's own.

const (
	pricesV1 = `{"type":"record","name":"Price","namespace":"streamyard.test","fields":[
  {"name":"store_id","type":"string"},{"name":"sku","type":"string"},{"name":"price_minor","type":"long"}]}`
	// v2 adds a field with a default: FULL-compatible with v1.
	pricesV2 = `{"type":"record","name":"Price","namespace":"streamyard.test","fields":[
  {"name":"store_id","type":"string"},{"name":"sku","type":"string"},{"name":"price_minor","type":"long"},
  {"name":"currency","type":"string","default":"EUR"}]}`
	// v2 without the default: a v2 reader cannot read v1 records.
	pricesV2NoDefault = `{"type":"record","name":"Price","namespace":"streamyard.test","fields":[
  {"name":"store_id","type":"string"},{"name":"sku","type":"string"},{"name":"price_minor","type":"long"},
  {"name":"currency","type":"string"}]}`

	footfallV1 = `{"type":"record","name":"DoorCount","namespace":"analytics","fields":[
  {"name":"store_id","type":"string"},{"name":"door","type":"string"},{"name":"entered","type":"int"}]}`
	footfallV2 = `{"type":"record","name":"DoorCount","namespace":"analytics","fields":[
  {"name":"store_id","type":"string"},{"name":"door","type":"string"},{"name":"entered","type":"int"},
  {"name":"exited","type":"int","default":0}]}`
	// v3 sends the count as text: a reader expecting an int cannot resolve it.
	footfallV3 = `{"type":"record","name":"DoorCount","namespace":"analytics","fields":[
  {"name":"store_id","type":"string"},{"name":"door","type":"string"},{"name":"entered","type":"string"},
  {"name":"exited","type":"int","default":0}]}`
	footfallReader = `{"type":"record","name":"DoorCount","namespace":"analytics","fields":[
  {"name":"store_id","type":"string"},{"name":"entered","type":"int"},{"name":"exited","type":"int","default":0}]}`
)

// repo writes schema files into a fresh repository root.
func repo(t *testing.T, files map[string]string) string {
	t.Helper()
	root := t.TempDir()
	for rel, body := range files {
		path := filepath.Join(root, rel)
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	return root
}

func TestClientReadsSubjectsVersionsAndIds(t *testing.T) {
	f := newFakeRegistry(t)
	ids := f.seed("prices.v1-value", pricesV1, pricesV2)
	f.seed("footfall.v1-value", footfallV1)
	c := f.client()
	ctx := context.Background()

	subjects, err := c.Subjects(ctx)
	if err != nil || strings.Join(subjects, ",") != "footfall.v1-value,prices.v1-value" {
		t.Fatalf("Subjects = %v, %v", subjects, err)
	}
	versions, err := c.Versions(ctx, "prices.v1-value")
	if err != nil || len(versions) != 2 || versions[1] != 2 {
		t.Fatalf("Versions = %v, %v", versions, err)
	}
	v1, err := c.Version(ctx, "prices.v1-value", 1)
	if err != nil || v1.ID != ids[0] || v1.Version != 1 || v1.Subject != "prices.v1-value" || v1.Schema != pricesV1 {
		t.Fatalf("Version(1) = %+v, %v", v1, err)
	}
	latest, err := c.LatestVersion(ctx, "prices.v1-value")
	if err != nil || latest.Version != 2 || latest.ID != ids[1] {
		t.Fatalf("LatestVersion = %+v, %v", latest, err)
	}
	text, err := c.SchemaByID(ctx, ids[1])
	if err != nil || text != pricesV2 {
		t.Fatalf("SchemaByID(%d) = %q, %v", ids[1], text, err)
	}
	of, err := c.SubjectsOfID(ctx, ids[1])
	if err != nil || len(of) != 1 || of[0] != (registry.SubjectVersion{Subject: "prices.v1-value", Version: 2}) {
		t.Fatalf("SubjectsOfID = %v, %v", of, err)
	}
}

func TestClientSendsCredentialsAndTheRegistryMediaType(t *testing.T) {
	var got *http.Request
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		got = r
		_, _ = w.Write([]byte(`[]`))
	}))
	defer srv.Close()
	c := registry.New(kafkax.Identity{SRURL: srv.URL, SRUser: "verifier", SRPass: "p"})
	if _, err := c.Subjects(context.Background()); err != nil {
		t.Fatal(err)
	}
	if u, p, ok := got.BasicAuth(); !ok || u != "verifier" || p != "p" {
		t.Errorf("basic auth %q %q %v", u, p, ok)
	}
	if got.Header.Get("Accept") != "application/vnd.schemaregistry.v1+json" {
		t.Errorf("Accept %q", got.Header.Get("Accept"))
	}

	anon := registry.New(kafkax.Identity{SRURL: srv.URL})
	if _, err := anon.Subjects(context.Background()); err != nil {
		t.Fatal(err)
	}
	if _, _, ok := got.BasicAuth(); ok {
		t.Error("a client without a user sent basic auth")
	}
}

func TestClientEscapesSubjectNames(t *testing.T) {
	f := newFakeRegistry(t)
	f.seed("sbx1.prices.v1-value", pricesV1)
	if _, err := f.client().Versions(context.Background(), "sbx1.prices.v1-value"); err != nil {
		t.Fatal(err)
	}
	// A slash in a name stays inside its path segment.
	_, err := f.client().Versions(context.Background(), "a/b")
	var se *registry.StatusError
	if !errors.As(err, &se) || se.Code != 40401 || !strings.Contains(se.Message, "'a/b'") {
		t.Errorf("Versions(a/b) = %v, want subject a/b not found", err)
	}
}

func TestStatusErrors(t *testing.T) {
	f := newFakeRegistry(t)
	c := f.client()
	_, err := c.Versions(context.Background(), "nothing-value")
	var se *registry.StatusError
	if !errors.As(err, &se) || se.Status != 404 || se.Code != 40401 || !strings.Contains(se.Message, "not found") {
		t.Fatalf("Versions of an unknown subject = %#v", err)
	}
	if !registry.IsNotFound(err) || registry.IsIncompatible(err) {
		t.Errorf("IsNotFound %v IsIncompatible %v", registry.IsNotFound(err), registry.IsIncompatible(err))
	}
	if err.Error() != "registry: Subject 'nothing-value' not found. (HTTP 404, code 40401)" {
		t.Errorf("Error() = %q", err.Error())
	}

	bad := registry.New(kafkax.Identity{SRURL: f.srv.URL, SRUser: "builder", SRPass: "wrong"})
	_, err = bad.Subjects(context.Background())
	if !errors.As(err, &se) || se.Status != 401 {
		t.Errorf("wrong password: %v", err)
	}

	plain := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, "upstream connect error", http.StatusBadGateway)
	}))
	defer plain.Close()
	_, err = registry.New(kafkax.Identity{SRURL: plain.URL}).Subjects(context.Background())
	if !errors.As(err, &se) || se.Status != 502 || se.Message != "upstream connect error" {
		t.Errorf("non-JSON refusal = %#v, want the body as the message", err)
	}
	if (&registry.StatusError{Status: 503}).Error() != "registry: HTTP 503" {
		t.Errorf("an empty message renders as %q", (&registry.StatusError{Status: 503}).Error())
	}
	if registry.IsNotFound(errors.New("404")) {
		t.Error("IsNotFound of a plain error")
	}
}

func TestRegisterLookupAndCompatibility(t *testing.T) {
	f := newFakeRegistry(t)
	c := f.client()
	ctx := context.Background()
	id1, err := c.Register(ctx, "prices.v1-value", pricesV1)
	if err != nil {
		t.Fatal(err)
	}
	if again, err := c.Register(ctx, "prices.v1-value", pricesV1); err != nil || again != id1 {
		t.Errorf("registering the same schema again = %d, %v; want the existing id %d", again, err, id1)
	}
	if err := c.SetCompatibility(ctx, "prices.v1-value", "FULL"); err != nil {
		t.Fatal(err)
	}
	if level, err := c.Compatibility(ctx, "prices.v1-value"); err != nil || level != "FULL" {
		t.Errorf("Compatibility = %q, %v", level, err)
	}
	if level, err := c.Compatibility(ctx, "footfall.v1-value"); err != nil || level != "BACKWARD" {
		t.Errorf("Compatibility of a subject without a level = %q, %v; want the global level", level, err)
	}

	ok, msgs, err := c.CheckCompatible(ctx, "prices.v1-value", pricesV2NoDefault)
	if err != nil || ok || len(msgs) == 0 {
		t.Errorf("CheckCompatible(no default) = %v, %v, %v; want incompatible with reasons", ok, msgs, err)
	}
	if ok, _, err := c.CheckCompatible(ctx, "prices.v1-value", pricesV2); err != nil || !ok {
		t.Errorf("CheckCompatible(v2) = %v, %v", ok, err)
	}
	if ok, _, err := c.CheckCompatible(ctx, "new-subject-value", pricesV2NoDefault); err != nil || !ok {
		t.Errorf("CheckCompatible against a subject with no versions = %v, %v; want compatible", ok, err)
	}

	_, err = c.Register(ctx, "prices.v1-value", pricesV2NoDefault)
	if !registry.IsIncompatible(err) {
		t.Fatalf("registering an incompatible version = %v, want a 409", err)
	}
	id2, err := c.Register(ctx, "prices.v1-value", pricesV2)
	if err != nil || id2 == id1 {
		t.Fatalf("Register(v2) = %d, %v", id2, err)
	}
	sv, err := c.Lookup(ctx, "prices.v1-value", pricesV2)
	if err != nil || sv.Version != 2 || sv.ID != id2 {
		t.Errorf("Lookup(v2) = %+v, %v", sv, err)
	}
	if _, err := c.Lookup(ctx, "prices.v1-value", footfallV1); !registry.IsNotFound(err) {
		t.Errorf("Lookup of a schema the subject lacks = %v, want 404", err)
	}
}

func TestDeleteSubjectIsSoft(t *testing.T) {
	f := newFakeRegistry(t)
	ids := f.seed("prices.v1-value", pricesV1)
	c := f.client()
	ctx := context.Background()
	if err := c.DeleteSubject(ctx, "prices.v1-value"); err != nil {
		t.Fatal(err)
	}
	if _, err := c.Versions(ctx, "prices.v1-value"); !registry.IsNotFound(err) {
		t.Errorf("Versions after delete = %v, want 404", err)
	}
	// The id still resolves: records written with it can still be read.
	if text, err := c.SchemaByID(ctx, ids[0]); err != nil || text != pricesV1 {
		t.Errorf("SchemaByID after the subject's delete = %q, %v", text, err)
	}
}

// The environment wins over the credentials file (kafkax), so this holds in a workstation too.
func TestFromEnvUsesTheProcessIdentity(t *testing.T) {
	f := newFakeRegistry(t)
	f.seed("prices.v1-value", pricesV1)
	t.Setenv("KAFKA_BROKERS", "127.0.0.1:1")
	t.Setenv("KAFKA_USER", "")
	t.Setenv("SR_URL", f.srv.URL)
	t.Setenv("SR_USER", f.user)
	t.Setenv("SR_PASSWORD", f.pass)
	c, err := registry.FromEnv()
	if err != nil {
		t.Fatal(err)
	}
	if subjects, err := c.Subjects(context.Background()); err != nil || len(subjects) != 1 {
		t.Errorf("Subjects through FromEnv = %v, %v", subjects, err)
	}
}

// ---- check-schemas ----

func owned(versions ...string) map[string]string {
	files := map[string]string{}
	for i, v := range versions {
		files[filepath.Join("schemas", "prices.v1-value", "v"+string(rune('1'+i))+".avsc")] = v
	}
	return files
}

func TestCheckSchemasRegistersMissingVersionsInOrder(t *testing.T) {
	f := newFakeRegistry(t)
	f.setLevel("prices.v1-value", "FULL")
	root := repo(t, owned(pricesV1, pricesV2))
	var out bytes.Buffer
	if err := registry.CheckSchemas(context.Background(), f.client(), root, true, &out); err != nil {
		t.Fatal(err)
	}
	want := "check-schemas: prices.v1-value v1 registered now (id 1)\ncheck-schemas: prices.v1-value v2 registered now (id 2)\n"
	if out.String() != want {
		t.Errorf("output:\n%s\nwant:\n%s", out.String(), want)
	}
	out.Reset()
	if err := registry.CheckSchemas(context.Background(), f.client(), root, false, &out); err != nil {
		t.Fatalf("a second check with nothing to register: %v", err)
	}
	if !strings.Contains(out.String(), "prices.v1-value v2 registered (id 2)") {
		t.Errorf("second run output %q", out.String())
	}
}

func TestCheckSchemasWithoutRegisterRefusesAMissingVersion(t *testing.T) {
	f := newFakeRegistry(t)
	f.seed("prices.v1-value", pricesV1)
	err := registry.CheckSchemas(context.Background(), f.client(), repo(t, owned(pricesV1, pricesV2)), false, &bytes.Buffer{})
	if err == nil || err.Error() != "check-schemas: prices.v1-value: v2 is not registered" {
		t.Fatalf("CheckSchemas = %v", err)
	}
	for _, r := range f.seen() {
		if strings.HasPrefix(r, "POST /subjects/prices.v1-value/versions") {
			t.Errorf("a check without register registered: %s", r)
		}
	}
}

func TestCheckSchemasRefusesAFileThatDiffersFromTheRegistry(t *testing.T) {
	f := newFakeRegistry(t)
	f.seed("prices.v1-value", pricesV1)
	err := registry.CheckSchemas(context.Background(), f.client(), repo(t, owned(pricesV2)), true, &bytes.Buffer{})
	if err == nil || !strings.Contains(err.Error(), "prices.v1-value: v1 differs from the registered version 1 (id 1)") {
		t.Fatalf("CheckSchemas = %v", err)
	}
}

func TestCheckSchemasIgnoresFormattingDifferences(t *testing.T) {
	f := newFakeRegistry(t)
	f.seed("prices.v1-value", pricesV1)
	pretty := strings.ReplaceAll(pricesV1, ",", ",\n    ")
	pretty = strings.Replace(pretty, `"name":"Price",`, `"name":"Price", "doc": "a price",`, 1)
	if err := registry.CheckSchemas(context.Background(), f.client(), repo(t, owned(pretty)), false, &bytes.Buffer{}); err != nil {
		t.Fatalf("a reformatted, documented copy of v1: %v (fingerprints compare canonical forms)", err)
	}
}

func TestCheckSchemasRefusesMoreRegisteredVersionsThanFiles(t *testing.T) {
	f := newFakeRegistry(t)
	f.seed("prices.v1-value", pricesV1, pricesV2)
	err := registry.CheckSchemas(context.Background(), f.client(), repo(t, owned(pricesV1)), true, &bytes.Buffer{})
	if err == nil || !strings.Contains(err.Error(), "the registry has 2 versions, schemas/ has 1") {
		t.Fatalf("CheckSchemas = %v", err)
	}
}

func TestCheckSchemasReportsTheRegistrysVerdict(t *testing.T) {
	f := newFakeRegistry(t)
	f.seed("prices.v1-value", pricesV1)
	f.setLevel("prices.v1-value", "FULL")
	err := registry.CheckSchemas(context.Background(), f.client(), repo(t, owned(pricesV1, pricesV2NoDefault)), true, &bytes.Buffer{})
	if err == nil || !strings.HasPrefix(err.Error(), "check-schemas: prices.v1-value: v2 is not FULL-compatible with v1: Schema being registered is incompatible") {
		t.Fatalf("CheckSchemas = %v", err)
	}
	if versions, _ := f.client().Versions(context.Background(), "prices.v1-value"); len(versions) != 1 {
		t.Errorf("the refused version was registered: %v", versions)
	}
}

func TestCheckSchemasInANamespaceRegistersUnderItsOwnSubjectAtProductionsLevel(t *testing.T) {
	f := newFakeRegistry(t)
	f.seed("prices.v1-value", pricesV1)
	f.setLevel("prices.v1-value", "FULL")
	t.Setenv("SY_NAMESPACE", "sbx1")
	var out bytes.Buffer
	if err := registry.CheckSchemas(context.Background(), f.client(), repo(t, owned(pricesV1, pricesV2)), true, &out); err != nil {
		t.Fatal(err)
	}
	c := f.client()
	if level, _ := c.Compatibility(context.Background(), "sbx1.prices.v1-value"); level != "FULL" {
		t.Errorf("the sandbox subject's level is %q, want production's FULL", level)
	}
	if versions, _ := c.Versions(context.Background(), "sbx1.prices.v1-value"); len(versions) != 2 {
		t.Errorf("sandbox versions %v, want 2", versions)
	}
	if versions, _ := c.Versions(context.Background(), "prices.v1-value"); len(versions) != 1 {
		t.Errorf("production's subject has %v; a sandbox must not register there", versions)
	}
	if !strings.Contains(out.String(), "sbx1.prices.v1-value v1 registered now (id 1)") {
		t.Errorf("output %q: v1's text is already registered, so it keeps its id", out.String())
	}
}

// ---- check-schemas --reader ----

func readerRepo(t *testing.T) string {
	return repo(t, map[string]string{filepath.Join("schemas", "consumers", "footfall.v1-value.reader.avsc"): footfallReader})
}

func TestCheckReadersResolvesEveryWriterVersion(t *testing.T) {
	f := newFakeRegistry(t)
	f.seed("footfall.v1-value", footfallV1, footfallV2)
	var out bytes.Buffer
	if err := registry.CheckReaders(context.Background(), f.client(), readerRepo(t), &out); err != nil {
		t.Fatal(err)
	}
	want := "check-schemas --reader: footfall.v1-value v1 (id 1): ok\ncheck-schemas --reader: footfall.v1-value v2 (id 2): ok\n"
	if out.String() != want {
		t.Errorf("output:\n%s\nwant:\n%s", out.String(), want)
	}
}

func TestCheckReadersNamesTheVersionsItCannotRead(t *testing.T) {
	f := newFakeRegistry(t)
	f.seed("footfall.v1-value", footfallV1, footfallV2, footfallV3)
	var out bytes.Buffer
	err := registry.CheckReaders(context.Background(), f.client(), readerRepo(t), &out)
	if err == nil || err.Error() != "check-schemas --reader: 1 writer version(s) cannot be read: footfall.v1-value v3" {
		t.Fatalf("CheckReaders = %v", err)
	}
	lines := strings.Split(strings.TrimSpace(out.String()), "\n")
	if len(lines) != 3 || !strings.Contains(lines[2], "v3 (id 3): FAIL") || !strings.HasSuffix(lines[1], ": ok") {
		t.Errorf("output %q: every version is reported, the failing one with the reason", out.String())
	}
}

func TestCheckReadersOfASubjectTheRegistryLacks(t *testing.T) {
	f := newFakeRegistry(t)
	err := registry.CheckReaders(context.Background(), f.client(), readerRepo(t), &bytes.Buffer{})
	if err == nil || !strings.Contains(err.Error(), "footfall.v1-value") {
		t.Fatalf("CheckReaders = %v, want an error naming the subject", err)
	}
}

func TestCheckReadersWithNoReaders(t *testing.T) {
	f := newFakeRegistry(t)
	var out bytes.Buffer
	if err := registry.CheckReaders(context.Background(), f.client(), t.TempDir(), &out); err != nil || out.Len() != 0 {
		t.Errorf("CheckReaders of a tree without readers = %v, %q", err, out.String())
	}
}
