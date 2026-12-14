package codegen

// streamctl gen (ADR 0016): the repository's generated packages are what the generator makes of
// its schemas today, and the Go each Avro construct becomes. gen/avro is never edited by hand; a
// schema change without `streamctl gen` fails here, as it fails the gate's H1-gen-stale.

import (
	"bytes"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"gopkg.in/yaml.v3"

	"streamyard/pkg/registry"
)

const genRepoRoot = "../.."

// copyTree copies a directory of the repository into root.
func copyTree(t *testing.T, root, rel string) {
	t.Helper()
	src := filepath.Join(genRepoRoot, rel)
	err := filepath.WalkDir(src, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		r, _ := filepath.Rel(src, path)
		dst := filepath.Join(root, rel, r)
		if d.IsDir() {
			return os.MkdirAll(dst, 0o755)
		}
		data, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		return os.WriteFile(dst, data, 0o644)
	})
	if err != nil {
		t.Fatal(err)
	}
}

func TestTheGeneratedPackagesAreCurrent(t *testing.T) {
	root := t.TempDir()
	copyTree(t, root, "schemas")
	res, err := Run(root)
	if err != nil {
		t.Fatal(err)
	}
	if len(res.Outputs) == 0 {
		t.Fatal("nothing generated")
	}
	for rel := range res.Outputs {
		got, err := os.ReadFile(filepath.Join(root, rel))
		if err != nil {
			t.Fatal(err)
		}
		want, err := os.ReadFile(filepath.Join(genRepoRoot, rel))
		if err != nil {
			t.Errorf("%s is generated but not in the repository (streamctl gen)", rel)
			continue
		}
		if !bytes.Equal(got, want) {
			t.Errorf("%s differs from what streamctl gen writes: run it, and never edit gen/ by hand", rel)
		}
	}
	got, _ := os.ReadFile(filepath.Join(root, SumPath))
	want, _ := os.ReadFile(filepath.Join(genRepoRoot, SumPath))
	if !bytes.Equal(got, want) {
		t.Errorf("%s is stale (streamctl gen)", SumPath)
	}
	entries, err := os.ReadDir(filepath.Join(genRepoRoot, OutDir))
	if err != nil {
		t.Fatal(err)
	}
	for _, e := range entries {
		if e.IsDir() {
			if _, ok := res.Outputs[filepath.Join(OutDir, e.Name(), e.Name()+".go")]; !ok {
				t.Errorf("%s/%s is in the repository but no subject of %s maps to it", OutDir, e.Name(), ConfigPath)
			}
		}
	}
}

func TestRunTakesTheLatestVersionOfAnOwnedSubject(t *testing.T) {
	root := t.TempDir()
	copyTree(t, root, "schemas")
	if _, err := Run(root); err != nil {
		t.Fatal(err)
	}
	owned, err := registry.LocalSubjects(root)
	if err != nil {
		t.Fatal(err)
	}
	for subject, vs := range owned {
		latest := vs[len(vs)-1]
		var pkg string
		for s, p := range readConfig(t, root).Packages {
			if s == subject {
				pkg = p
			}
		}
		if pkg == "" {
			continue
		}
		src, err := os.ReadFile(filepath.Join(root, OutDir, pkg, pkg+".go"))
		if err != nil {
			t.Fatal(err)
		}
		if !strings.Contains(string(src), "from "+filepath.ToSlash(latest.Path)+". DO NOT EDIT.") {
			t.Errorf("%s: generated from something other than its latest version %s", subject, latest.Path)
		}
	}
}

func readConfig(t *testing.T, root string) Config {
	t.Helper()
	data, err := os.ReadFile(filepath.Join(root, ConfigPath))
	if err != nil {
		t.Fatal(err)
	}
	var cfg Config
	if err := yaml.Unmarshal(data, &cfg); err != nil {
		t.Fatal(err)
	}
	return cfg
}

func TestRunRemovesAPackageNoSubjectMapsTo(t *testing.T) {
	root := t.TempDir()
	copyTree(t, root, "schemas")
	stale := filepath.Join(root, OutDir, "retiredthing")
	if err := os.MkdirAll(stale, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(stale, "retiredthing.go"), []byte("package retiredthing\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err := Run(root); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(stale); !os.IsNotExist(err) {
		t.Fatalf("%s is still there", stale)
	}
}

func TestRunRefusesASubjectWithoutASchema(t *testing.T) {
	root := t.TempDir()
	copyTree(t, root, "schemas")
	cfg, err := os.ReadFile(filepath.Join(root, ConfigPath))
	if err != nil {
		t.Fatal(err)
	}
	cfg = append(cfg, []byte("  vouchers.v1-value: vouchers\n")...)
	if err := os.WriteFile(filepath.Join(root, ConfigPath), cfg, 0o644); err != nil {
		t.Fatal(err)
	}
	_, err = Run(root)
	if err == nil || !strings.Contains(err.Error(), "vouchers.v1-value has no schema file in schemas/") {
		t.Fatalf("%v", err)
	}
}

const testSchema = `{
  "type": "record", "name": "GiftCard", "namespace": "sy.test",
  "doc": "A gift card sold at a till.",
  "fields": [
    {"name": "card_id", "type": "string"},
    {"name": "sku", "type": "string", "doc": "The card's SKU."},
    {"name": "amount_minor", "type": "long"},
    {"name": "uses", "type": "int"},
    {"name": "issued_at", "type": {"type": "long", "logicalType": "timestamp-millis"}},
    {"name": "psp_reference", "type": ["null", "string"], "default": null},
    {"name": "three_ds", "type": "boolean", "default": false},
    {"name": "kind", "type": {"type": "enum", "name": "CardKind", "symbols": ["PLASTIC", "E_GIFT", "OTHER"], "default": "OTHER"}},
    {"name": "tags", "type": ["null", {"type": "array", "items": "string"}], "default": null},
    {"name": "limits", "type": {"type": "map", "values": "long"}},
    {"name": "checksum", "type": {"type": "fixed", "name": "Checksum", "size": 4}},
    {"name": "store", "type": ["null", {"type": "record", "name": "IssuingStore", "fields": [
      {"name": "store_id", "type": "string"},
      {"name": "kind", "type": "CardKind"}
    ]}], "default": null},
    {"name": "extra", "type": ["null", "string", "long"], "default": null},
    {"name": "rate", "type": "double"},
    {"name": "score", "type": "float"},
    {"name": "blob", "type": "bytes"}
  ]
}`

func TestGenerate(t *testing.T) {
	src, err := generate("giftcards.v1-value", "giftcards", registry.LocalVersion{Subject: "giftcards.v1-value", Version: 3,
		Path: "schemas/giftcards.v1-value/v3.avsc", Text: testSchema})
	if err != nil {
		t.Fatal(err)
	}
	out := string(src)
	for _, want := range []string{
		"// Code generated by streamctl gen from schemas/giftcards.v1-value/v3.avsc. DO NOT EDIT.",
		"package giftcards",
		`import "time"`,
		`const Subject = "giftcards.v1-value"`,
		"const Version = 3",
		"type Record = GiftCard",
		"// GiftCard is a gift card sold at a till.",
		"CardID string `avro:\"card_id\"`",
		"// The card's SKU.",
		"SKU string `avro:\"sku\"`",
		"AmountMinor int64 `avro:\"amount_minor\"`",
		"Uses int32 `avro:\"uses\"`",
		"IssuedAt time.Time `avro:\"issued_at\"`",
		"PSPReference *string `avro:\"psp_reference\"`",
		"ThreeDS bool `avro:\"three_ds\"`",
		"Kind CardKind `avro:\"kind\"`",
		"Tags []string `avro:\"tags\"`",
		"Limits map[string]int64 `avro:\"limits\"`",
		"Checksum [4]byte `avro:\"checksum\"`",
		"Store *IssuingStore `avro:\"store\"`",
		"Extra any `avro:\"extra\"`",
		"Rate float64 `avro:\"rate\"`",
		"Score float32 `avro:\"score\"`",
		"Blob []byte `avro:\"blob\"`",
		"// CardKind is the Avro enum sy.test.CardKind.",
		"// Symbols a writer has and this reader lacks read as OTHER.",
		`CardKindPlastic CardKind = "PLASTIC"`,
		`CardKindEGift CardKind = "E_GIFT"`,
		"// IssuingStore is the Avro record sy.test.IssuingStore.",
		"StoreID string `avro:\"store_id\"`",
	} {
		if !strings.Contains(normalizeSpace(out), normalizeSpace(want)) {
			t.Errorf("generated code lacks %q", want)
		}
	}
	// A type used twice is declared once.
	if n := strings.Count(out, "type CardKind string"); n != 1 {
		t.Errorf("CardKind declared %d times", n)
	}
	// The schema text is embedded as the reader schema.
	if !strings.Contains(out, "const Schema = `{") || !strings.Contains(out, `"name": "GiftCard"`) {
		t.Error("the reader schema is not embedded")
	}
}

// For another team's topic the types come from our reader schema, with version 0.
func TestGenerateFromAReaderSchema(t *testing.T) {
	src, err := generate("giftcards.v1-value", "giftcards", registry.LocalVersion{Subject: "giftcards.v1-value",
		Path: "schemas/consumers/giftcards.v1-value.reader.avsc", Text: testSchema})
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(src), "const Version = 0") || !strings.Contains(string(src), "another team's topic through our reader schema") {
		t.Fatalf("%s", src)
	}
}

func TestGenerateRefusesANonRecord(t *testing.T) {
	_, err := generate("x", "x", registry.LocalVersion{Path: "schemas/x/v1.avsc", Text: `{"type": "enum", "name": "X", "symbols": ["A"]}`})
	if err == nil || !strings.Contains(err.Error(), "top-level schema must be a record") {
		t.Fatalf("%v", err)
	}
}

func TestGoName(t *testing.T) {
	for in, want := range map[string]string{
		"order_id": "OrderID", "sku": "SKU", "psp_reference": "PSPReference", "three_ds": "ThreeDS",
		"api_url": "APIURL", "occurred_at": "OccurredAt", "HOME_DELIVERY": "HOMEDELIVERY", "home_delivery": "HomeDelivery",
		"sy.orders.Order": "SyOrdersOrder", "line-total": "LineTotal", "x": "X",
	} {
		if got := goName(in); got != want {
			t.Errorf("goName(%q) = %q, want %q", in, got, want)
		}
	}
}

func normalizeSpace(s string) string { return strings.Join(strings.Fields(s), " ") }
