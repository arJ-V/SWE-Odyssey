package catalog

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"featurely/clients/go/featread/keys"
)

func TestLoadArrayAndSingle(t *testing.T) {
	c, err := Load("testdata/shop.json", "testdata/draft.json")
	if err != nil {
		t.Fatal(err)
	}
	want := []string{"test_basket_30d@1", "test_draft@1", "test_items_3d@1", "test_pickups_today@1", "test_visits_30d@1", "test_visits_30d@2"}
	if strings.Join(c.Refs(), " ") != strings.Join(want, " ") {
		t.Fatalf("refs %v", c.Refs())
	}
	v, err := c.Version("test_visits_30d@1")
	if err != nil {
		t.Fatal(err)
	}
	if v.Name != "test_visits_30d" || v.Number != 1 || v.View != "test_core" || v.Mode != "batch" || v.Dtype != "int" ||
		v.Policy != "zero" || !v.Served() || v.Slot[keys.PartValue].Field() != "test_visits_30d" {
		t.Fatalf("%+v", v)
	}
	draft, _ := c.Version("test_draft@1")
	if draft.Locked || draft.Served() || draft.Slot != nil {
		t.Fatalf("a draft is not served: %+v", draft)
	}
	offline, _ := c.Version("test_visits_30d@2")
	if !offline.Locked || offline.Served() {
		t.Fatalf("an offline version is not served: %+v", offline)
	}
	if _, err := c.Version("nope@1"); err == nil {
		t.Fatal("an unknown ref is an error")
	}
}

func TestLatestRecordWins(t *testing.T) {
	c, err := Load("testdata/shop.json")
	if err != nil {
		t.Fatal(err)
	}
	v, _ := c.Version("test_basket_30d@1")
	if v.SHA256 != strings.Repeat("3", 64) || v.Amendments != 1 {
		t.Fatalf("the amendment is authoritative: %+v", v)
	}
	lock, err := ReadLock("testdata/lock.json")
	if err != nil {
		t.Fatal(err)
	}
	slots := lock.Slots()
	if _, ok := slots["test_visits_30d@2"]; ok {
		t.Fatal("an offline version has no slot")
	}
	if got := slots["test_pickups_today@1"][keys.PartCounters].Key(); got != "fl:st:test_depot:{entity}" {
		t.Fatalf("the amended slot is the one in force: %s", got)
	}
}

func TestStreamingSpec(t *testing.T) {
	c, _ := Load("testdata/shop.json")
	v, _ := c.Version("test_items_3d@1")
	if strings.Join(v.Inputs, ",") != "picked,returned" || v.Aggregation != "sum" {
		t.Fatalf("%+v", v)
	}
	if n, err := v.WindowDays(); err != nil || n != 3 {
		t.Fatal(n, err)
	}
	b, _ := c.Version("test_visits_30d@1")
	if n, err := b.WindowDays(); err != nil || n != 30 {
		t.Fatal(n, err)
	}
	for _, w := range []string{"all", "48h", "0d", "d", ""} {
		v := &Version{Ref: "x@1", Window: w}
		if _, err := v.WindowDays(); err == nil {
			t.Errorf("window %q is not whole days", w)
		}
	}
}

func TestSlotRequest(t *testing.T) {
	c, _ := Load("testdata/shop.json")
	v, _ := c.Version("test_items_3d@1")
	got := v.SlotRequest()
	if got.Name != "test_items_3d" || got.Version != 1 || got.View != "test_depot" || got.Mode != "streaming" ||
		!got.Online || strings.Join(got.Inputs, ",") != "picked,returned" {
		t.Fatalf("%+v", got)
	}
	if _, ok := keys.SlotOf(v.SlotRequest()); !ok {
		t.Fatal("an online version has a slot")
	}
	off, _ := c.Version("test_visits_30d@2")
	if _, ok := keys.SlotOf(off.SlotRequest()); ok {
		t.Fatal("an offline version has none")
	}
}

func TestDirectoryAndStream(t *testing.T) {
	dir := t.TempDir()
	one := `{"ref": "a_x@1", "feature": {"view": "v", "entity": "customer"}, "version": {"mode": "batch", "dtype": "int", "online": true}, "lock": null}`
	two := `{"ref": "b_x@2", "feature": {"view": "v", "entity": "customer"}, "version": {"mode": "batch", "dtype": "int", "online": true}, "lock": null}`
	if err := os.WriteFile(filepath.Join(dir, "a.json"), []byte(one+"\n"+two+"\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "notes.txt"), []byte("not read"), 0o644); err != nil {
		t.Fatal(err)
	}
	c, err := Load(dir)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Join(c.Refs(), " ") != "a_x@1 b_x@2" {
		t.Fatal(c.Refs())
	}
	if err := os.WriteFile(filepath.Join(dir, "b.json"), []byte(one), 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err := Load(dir); err == nil || !strings.Contains(err.Error(), "twice") {
		t.Fatalf("a ref described twice: %v", err)
	}
}

func TestBadDocuments(t *testing.T) {
	cases := map[string]string{
		"no ref":          `{"feature": {"view": "v"}, "version": {"mode": "batch"}}`,
		"bad ref":         `{"ref": "x@0", "feature": {"view": "v"}, "version": {"mode": "batch"}}`,
		"no view":         `{"ref": "x@1", "feature": {}, "version": {"mode": "batch"}}`,
		"bad mode":        `{"ref": "x@1", "feature": {"view": "v"}, "version": {"mode": "lambda"}}`,
		"stream no input": `{"ref": "x@1", "feature": {"view": "v"}, "version": {"mode": "streaming", "stream": {"aggregation": "sum"}}}`,
	}
	for name, doc := range cases {
		docs, err := ParseDocs([]byte(doc))
		if err == nil {
			_, err = FromDoc(docs[0])
		}
		if err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
	if _, err := ParseDocs([]byte("  ")); err == nil {
		t.Error("an empty file is an error")
	}
}

func TestParseRef(t *testing.T) {
	name, k, err := ParseRef("customer_refund_rate_7d@2")
	if err != nil || name != "customer_refund_rate_7d" || k != 2 {
		t.Fatal(name, k, err)
	}
	for _, bad := range []string{"x", "@1", "x@", "x@a", "x@-1"} {
		if _, _, err := ParseRef(bad); err == nil {
			t.Errorf("%q accepted", bad)
		}
	}
}
