package registry_test

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"streamyard/pkg/registry"
)

// The repository's contracts (ADR 0001, 0016): schemas/<subject>/vN.avsc, readers in
// schemas/consumers, and schemas/registry.lock with a fingerprint of each.

func TestFingerprintIsOfTheCanonicalForm(t *testing.T) {
	a, err := registry.Fingerprint(pricesV1)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.HasPrefix(a, "sha256:") || len(a) != len("sha256:")+64 {
		t.Fatalf("Fingerprint = %q, want sha256:<64 hex>", a)
	}
	reformatted := strings.ReplaceAll(pricesV1, ",", " ,\n\t")
	documented := strings.Replace(pricesV1, `"name":"Price",`, `"name":"Price","doc":"Shelf prices.",`, 1)
	for name, text := range map[string]string{"reformatted": reformatted, "documented": documented} {
		b, err := registry.Fingerprint(text)
		if err != nil {
			t.Fatal(err)
		}
		if b != a {
			t.Errorf("%s copy fingerprints as %s, want %s (parsing canonical form ignores layout and docs)", name, b, a)
		}
	}
	c, _ := registry.Fingerprint(pricesV2)
	if c == a {
		t.Error("v1 and v2 have the same fingerprint")
	}
	if _, err := registry.Fingerprint(`{"type": "record"`); err == nil {
		t.Error("Fingerprint of an unparseable schema = nil error")
	}
}

func TestLocalSubjectsInVersionOrder(t *testing.T) {
	files := map[string]string{
		"schemas/footfall.v1-value/v1.avsc": footfallV1,
		"schemas/consumers/x.reader.avsc":   footfallReader,
		"schemas/prices.v1-value/README.md": "notes on the contract",
	}
	texts := []string{pricesV1, pricesV2}
	for i := 1; i <= 11; i++ {
		files[filepath.Join("schemas", "prices.v1-value", "v"+itoa(i)+".avsc")] = texts[(i+1)%2]
	}
	subjects, err := registry.LocalSubjects(repo(t, files))
	if err != nil {
		t.Fatal(err)
	}
	if len(subjects) != 2 {
		t.Fatalf("subjects %v, want prices and footfall (consumers is not a subject)", keys(subjects))
	}
	prices := subjects["prices.v1-value"]
	if len(prices) != 11 {
		t.Fatalf("%d versions of prices, want 11", len(prices))
	}
	for i, v := range prices {
		if v.Version != i+1 || v.Subject != "prices.v1-value" {
			t.Errorf("position %d holds %s v%d", i, v.Subject, v.Version)
		}
	}
	if prices[9].Path != filepath.Join("schemas", "prices.v1-value", "v10.avsc") {
		t.Errorf("v10 path %s: versions sort as numbers, not text", prices[9].Path)
	}
	if prices[0].Text != pricesV1 {
		t.Error("v1's text not read")
	}
}

func itoa(i int) string {
	if i < 10 {
		return string(rune('0' + i))
	}
	return itoa(i/10) + itoa(i%10)
}

func keys[V any](m map[string]V) []string {
	var out []string
	for k := range m {
		out = append(out, k)
	}
	return out
}

func TestLocalSubjectsRefusesAGap(t *testing.T) {
	root := repo(t, map[string]string{
		"schemas/prices.v1-value/v1.avsc": pricesV1,
		"schemas/prices.v1-value/v3.avsc": pricesV2,
	})
	_, err := registry.LocalSubjects(root)
	if err == nil || !strings.Contains(err.Error(), "v1..vN with no gap (found v3 after v1)") {
		t.Fatalf("LocalSubjects = %v", err)
	}
}

func TestReaders(t *testing.T) {
	root := repo(t, map[string]string{
		"schemas/consumers/footfall.v1-value.reader.avsc": footfallReader,
		"schemas/consumers/README.md":                     "readers of other teams' topics",
		"schemas/consumers/footfall.v1-value.avsc":        footfallV1,
	})
	readers, err := registry.Readers(root)
	if err != nil {
		t.Fatal(err)
	}
	r, ok := readers["footfall.v1-value"]
	if len(readers) != 1 || !ok || r.Version != 0 || r.Text != footfallReader {
		t.Fatalf("Readers = %+v", readers)
	}
	if r.Path != filepath.Join(registry.ReadersDir, "footfall.v1-value.reader.avsc") {
		t.Errorf("path %s", r.Path)
	}
	none, err := registry.Readers(t.TempDir())
	if err != nil || len(none) != 0 {
		t.Errorf("Readers without schemas/consumers = %v, %v", none, err)
	}
}

func TestComputeLockOrdersSubjectsThenVersionsThenTheReader(t *testing.T) {
	root := repo(t, map[string]string{
		"schemas/prices.v1-value/v1.avsc":                 pricesV1,
		"schemas/prices.v1-value/v2.avsc":                 pricesV2,
		"schemas/footfall.v1-value/v1.avsc":               footfallV1,
		"schemas/consumers/footfall.v1-value.reader.avsc": footfallReader,
		"schemas/consumers/prices.v1-value.reader.avsc":   pricesV1,
	})
	lock, err := registry.ComputeLock(root)
	if err != nil {
		t.Fatal(err)
	}
	var got []string
	for _, e := range lock {
		got = append(got, e.Subject+" "+e.Version)
		if !strings.HasPrefix(e.Fingerprint, "sha256:") {
			t.Errorf("%s %s: fingerprint %q", e.Subject, e.Version, e.Fingerprint)
		}
	}
	want := "footfall.v1-value 1,footfall.v1-value reader,prices.v1-value 1,prices.v1-value 2,prices.v1-value reader"
	if strings.Join(got, ",") != want {
		t.Errorf("lock order %v, want %s", got, want)
	}
}

func TestWriteLockThenReadLock(t *testing.T) {
	root := repo(t, map[string]string{
		"schemas/prices.v1-value/v1.avsc":                 pricesV1,
		"schemas/consumers/footfall.v1-value.reader.avsc": footfallReader,
	})
	lock, err := registry.ComputeLock(root)
	if err != nil {
		t.Fatal(err)
	}
	if err := registry.WriteLock(root, lock); err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(filepath.Join(root, registry.LockPath))
	if err != nil {
		t.Fatal(err)
	}
	if !strings.HasPrefix(string(data), "# Subject, version and fingerprint") || !strings.Contains(string(data), "Do not edit by hand") {
		t.Errorf("lock header:\n%s", data)
	}
	back, err := registry.ReadLock(root)
	if err != nil {
		t.Fatal(err)
	}
	if len(back) != len(lock) {
		t.Fatalf("read %d entries, wrote %d", len(back), len(lock))
	}
	for i := range lock {
		if back[i] != lock[i] {
			t.Errorf("entry %d: wrote %+v, read %+v", i, lock[i], back[i])
		}
	}
}

func TestReadLockRefusesAMalformedLine(t *testing.T) {
	root := repo(t, map[string]string{registry.LockPath: "# header\n\nprices.v1-value 1 sha256:ab\nprices.v1-value 2\n"})
	_, err := registry.ReadLock(root)
	if err == nil || !strings.Contains(err.Error(), registry.LockPath+":4:") {
		t.Fatalf("ReadLock = %v, want an error naming line 4", err)
	}
	if _, err := registry.ReadLock(t.TempDir()); err == nil {
		t.Error("ReadLock without a lock = nil error")
	}
}

// The repository's lock is the one its schema files call for (what `streamctl gen` writes and
// the gate's H1-schema-lock checks).
func TestTheRepositorysLockIsCurrent(t *testing.T) {
	root := filepath.Join("..", "..")
	want, err := registry.ComputeLock(root)
	if err != nil {
		t.Fatal(err)
	}
	got, err := registry.ReadLock(root)
	if err != nil {
		t.Fatal(err)
	}
	index := map[string]string{}
	for _, e := range got {
		index[e.Subject+" "+e.Version] = e.Fingerprint
	}
	for _, e := range want {
		if fp, ok := index[e.Subject+" "+e.Version]; !ok {
			t.Errorf("%s %s is not in %s (run streamctl gen)", e.Subject, e.Version, registry.LockPath)
		} else if fp != e.Fingerprint {
			t.Errorf("%s %s: lock has %s, the file is %s", e.Subject, e.Version, fp, e.Fingerprint)
		}
	}
	if len(got) != len(want) {
		t.Errorf("%s has %d entries, schemas/ calls for %d", registry.LockPath, len(got), len(want))
	}
}
