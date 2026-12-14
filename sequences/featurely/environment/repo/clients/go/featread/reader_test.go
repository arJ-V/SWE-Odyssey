package featread

import (
	"context"
	"errors"
	"sort"
	"strings"
	"testing"
	"time"

	"featurely/clients/go/featread/catalog"
	"featurely/clients/go/featread/codec"
	"featurely/clients/go/featread/keys"
)

// The fixtures place every version with the encoder itself, so these tests hold in any key format;
// the encoder's own shapes are tested in package keys and checked against keys.py by the gate.

var clockAt = time.Date(2025, 11, 12, 6, 0, 0, 0, time.UTC)

func batchVersion(name string, k int, view, dtype, policy string) *catalog.Version {
	v := &catalog.Version{Ref: name + "@" + itoa(k), Name: name, Number: k, Entity: "customer", View: view,
		Mode: "batch", Dtype: dtype, Policy: policy, Online: true, Locked: true, Window: "30d"}
	v.Slot, _ = keys.SlotOf(v.SlotRequest())
	return v
}

func streamVersion(name string, k int, view, window string, inputs ...string) *catalog.Version {
	v := &catalog.Version{Ref: name + "@" + itoa(k), Name: name, Number: k, Entity: "zone", View: view,
		Mode: "streaming", Dtype: "int", Policy: "zero", Online: true, Locked: true, Window: window,
		Inputs: inputs, Aggregation: "sum"}
	v.Slot, _ = keys.SlotOf(v.SlotRequest())
	return v
}

func itoa(n int) string { return string(rune('0' + n)) }

func mustCatalog(t *testing.T, versions ...*catalog.Version) *catalog.Catalog {
	t.Helper()
	c, err := catalog.New(versions...)
	if err != nil {
		t.Fatal(err)
	}
	return c
}

func putValue(t *testing.T, s *MapStore, v *catalog.Version, entity string, value any, cutoff time.Time) {
	t.Helper()
	raw, err := codec.Encode(value, v.Dtype)
	if err != nil {
		t.Fatal(err)
	}
	k, f := v.Slot[keys.PartValue].Fill(entity, "", "")
	s.HSet(k, f, raw)
	if !cutoff.IsZero() {
		ck, cf := v.Slot[keys.PartCutoff].Fill(entity, "", "")
		s.HSet(ck, cf, codec.EncodeInt(codec.TagInt, cutoff.UnixMilli()))
	}
}

func putCounter(s *MapStore, v *catalog.Version, entity, day, input string, n int) {
	k, f := v.Slot[keys.PartCounters].Fill(entity, day, input)
	s.HSet(k, f, []byte(itoa10(n)))
}

func itoa10(n int) string {
	if n < 0 {
		return "-" + itoa10(-n)
	}
	if n < 10 {
		return string(rune('0' + n))
	}
	return itoa10(n/10) + string(rune('0'+n%10))
}

func TestBatchValuesAndCutoffs(t *testing.T) {
	visits := batchVersion("test_visits_30d", 1, "test_core", "int", "zero")
	basket := batchVersion("test_basket_30d", 1, "test_core", "float64", "constant")
	refunds := batchVersion("test_refunds_90d", 1, "test_refunds", "int", "zero")
	store := NewMapStore()
	cut := time.Date(2025, 11, 12, 0, 0, 0, 0, time.UTC)
	putValue(t, store, visits, "d_0001", 12, cut)
	putValue(t, store, basket, "d_0001", 2500.5, cut)
	putValue(t, store, refunds, "d_0002", 1, cut.Add(-24*time.Hour))
	putValue(t, store, visits, "d_0002", nil, cut) // explicit missing (N)

	r, err := New(store, mustCatalog(t, visits, basket, refunds), WithClock(func() time.Time { return clockAt }))
	if err != nil {
		t.Fatal(err)
	}
	rows, err := r.Get(context.Background(), []string{"d_0001", "d_0002", "d_0003"},
		[]string{"test_visits_30d@1", "test_basket_30d@1", "test_refunds_90d@1"})
	if err != nil {
		t.Fatal(err)
	}
	one := rows["d_0001"]
	if one["test_visits_30d@1"].Value.Any() != int64(12) || !one["test_visits_30d@1"].Present ||
		!one["test_visits_30d@1"].Cutoff.Equal(cut) {
		t.Fatalf("visits %+v", one["test_visits_30d@1"])
	}
	if one["test_basket_30d@1"].Value.Any() != 2500.5 {
		t.Fatalf("basket %+v", one["test_basket_30d@1"])
	}
	if got := one["test_refunds_90d@1"]; got.Present || !got.Value.IsMissing() || got.Policy != "zero" || !got.Cutoff.IsZero() {
		t.Fatalf("nothing stored is missing, never filled: %+v", got)
	}
	two := rows["d_0002"]
	if got := two["test_visits_30d@1"]; got.Present || !got.Value.IsMissing() || !got.Cutoff.Equal(cut) {
		t.Fatalf("explicit missing keeps its cutoff: %+v", got)
	}
	if got := two["test_refunds_90d@1"]; got.Value.Any() != int64(1) || !got.Cutoff.Equal(cut.Add(-24*time.Hour)) {
		t.Fatalf("each view's hash has its own cutoff: %+v", got)
	}
	if got := rows["d_0003"]["test_basket_30d@1"]; got.Present || got.Policy != "constant" {
		t.Fatalf("absent entity: %+v", got)
	}
}

func TestStreamingWindow(t *testing.T) {
	today := streamVersion("test_pickups_today", 1, "test_depot", "1d", "count")
	items := streamVersion("test_items_3d", 1, "test_depot", "3d", "picked", "returned")
	store := NewMapStore()
	putCounter(store, today, "z_test_01", "20251112", "count", 5)
	putCounter(store, today, "z_test_01", "20251111", "count", 40) // yesterday: outside a 1d window
	putCounter(store, items, "z_test_01", "20251112", "picked", 3)
	putCounter(store, items, "z_test_01", "20251111", "returned", -1)
	putCounter(store, items, "z_test_01", "20251110", "picked", 10)
	putCounter(store, items, "z_test_01", "20251109", "picked", 100) // four days back: outside

	r, err := New(store, mustCatalog(t, today, items), WithClock(func() time.Time { return clockAt }))
	if err != nil {
		t.Fatal(err)
	}
	rows, err := r.Get(context.Background(), []string{"z_test_01", "z_test_02"}, []string{"test_pickups_today@1", "test_items_3d@1"})
	if err != nil {
		t.Fatal(err)
	}
	if got := rows["z_test_01"]["test_pickups_today@1"]; got.Value.Any() != int64(5) || !got.Present ||
		strings.Join(got.Days, ",") != "20251112" {
		t.Fatalf("today %+v", got)
	}
	if got := rows["z_test_01"]["test_items_3d@1"]; got.Value.Any() != int64(12) ||
		strings.Join(got.Days, ",") != "20251110,20251111,20251112" {
		t.Fatalf("3d %+v", got)
	}
	if got := rows["z_test_02"]["test_pickups_today@1"]; got.Value.Any() != int64(0) || got.Present {
		t.Fatalf("no counters sum to 0, not present: %+v", got)
	}
}

func TestWindowDaysAcrossAMonth(t *testing.T) {
	got := WindowDays(time.Date(2024, 3, 1, 0, 0, 0, 0, time.UTC), 3)
	if strings.Join(got, ",") != "20240228,20240229,20240301" {
		t.Fatal(got)
	}
	// The day is UTC's, whatever zone the clock is in.
	chicago := time.FixedZone("CST", -6*3600)
	got = WindowDays(time.Date(2025, 11, 11, 20, 0, 0, 0, chicago), 1)
	if strings.Join(got, ",") != "20251112" {
		t.Fatal(got)
	}
}

func TestBadCounter(t *testing.T) {
	today := streamVersion("test_pickups_today", 1, "test_depot", "1d", "count")
	store := NewMapStore()
	k, f := today.Slot[keys.PartCounters].Fill("z_test_01", "20251112", "count")
	store.HSet(k, f, []byte("I\x00"))
	r, _ := New(store, mustCatalog(t, today), WithClock(func() time.Time { return clockAt }))
	if _, err := r.Get(context.Background(), []string{"z_test_01"}, []string{"test_pickups_today@1"}); err == nil {
		t.Fatal("a counter that is not an integer is an error")
	}
}

func TestBadValue(t *testing.T) {
	visits := batchVersion("test_visits_30d", 1, "test_core", "int", "zero")
	store := NewMapStore()
	k, f := visits.Slot[keys.PartValue].Fill("d_0001", "", "")
	store.HSet(k, f, []byte("X"))
	r, _ := New(store, mustCatalog(t, visits))
	_, err := r.Get(context.Background(), []string{"d_0001"}, []string{"test_visits_30d@1"})
	if !errors.Is(err, codec.ErrNotCodec) {
		t.Fatal(err)
	}
}

func TestRefusals(t *testing.T) {
	visits := batchVersion("test_visits_30d", 1, "test_core", "int", "zero")
	moved := batchVersion("test_moved_30d", 1, "test_core", "int", "zero")
	moved.Slot = keys.Slot{keys.PartValue: {"fl:elsewhere:{entity}", "test_moved_30d"}, keys.PartCutoff: moved.Slot[keys.PartCutoff]}
	_, err := New(NewMapStore(), mustCatalog(t, visits, moved))
	var slotErr *SlotError
	if !errors.As(err, &slotErr) || len(slotErr.Mismatches) != 1 || slotErr.Mismatches[0].Ref != "test_moved_30d@1" {
		t.Fatalf("a slot the encoder does not build: %v", err)
	}
	if !strings.Contains(err.Error(), "fl:elsewhere:{entity}") {
		t.Fatal(err)
	}

	ratio := streamVersion("test_rate_7d", 1, "test_depot", "7d", "num", "den")
	ratio.Aggregation = "ratio"
	if _, err := New(NewMapStore(), mustCatalog(t, ratio)); !errors.Is(err, ErrUnsupported) {
		t.Fatalf("an unknown aggregation: %v", err)
	}
	rolling := streamVersion("test_rolling", 1, "test_depot", "24h", "count")
	if _, err := New(NewMapStore(), mustCatalog(t, rolling)); !errors.Is(err, ErrUnsupported) {
		t.Fatalf("a window that is not days: %v", err)
	}

	offline := batchVersion("test_offline", 1, "test_core", "int", "zero")
	offline.Online, offline.Slot = false, nil
	draft := batchVersion("test_draft", 1, "test_core", "int", "zero")
	draft.Locked = false
	r, err := New(NewMapStore(), mustCatalog(t, visits, offline, draft))
	if err != nil {
		t.Fatal(err)
	}
	for _, ref := range []string{"test_offline@1", "test_draft@1"} {
		if _, err := r.Get(context.Background(), []string{"d_0001"}, []string{ref}); !errors.Is(err, ErrNotServed) {
			t.Errorf("%s: %v", ref, err)
		}
	}
	if _, err := r.Get(context.Background(), []string{"d_0001"}, []string{"nope@1"}); err == nil {
		t.Error("a ref outside the catalog")
	}
}

func TestKeyFormat(t *testing.T) {
	store := NewMapStore()
	r, _ := New(store, mustCatalog(t))
	if err := r.CheckKeyFormat(context.Background()); err != nil {
		t.Fatal("no record is this format:", err)
	}
	store.Set(keys.StateKey("key_format"), []byte(itoa10(keys.KeyFormat)))
	if err := r.CheckKeyFormat(context.Background()); err != nil {
		t.Fatal(err)
	}
	store.Set(keys.StateKey("key_format"), []byte(itoa10(keys.KeyFormat+1)))
	if err := r.CheckKeyFormat(context.Background()); !errors.Is(err, ErrKeyFormat) {
		t.Fatal(err)
	}
}

func TestEntitiesAndEntityKeys(t *testing.T) {
	visits := batchVersion("test_visits_30d", 1, "test_core", "int", "zero")
	today := streamVersion("test_pickups_today", 1, "test_core", "1d", "count")
	store := NewMapStore()
	ids := []string{"d_0001", "d_0001:a", "d_00*1", "d_0002", `d_0\03`}
	for _, id := range ids {
		putValue(t, store, visits, id, 1, clockAt)
	}
	putCounter(store, today, "d_0001", "20251112", "count", 1)
	putValue(t, store, batchVersion("test_other", 1, "test_other_view", "int", "zero"), "d_0009", 1, clockAt)
	store.Set(keys.StateKey("cursor", "orders"), []byte("3"))

	got, err := Entities(context.Background(), store, "test_core")
	if err != nil {
		t.Fatal(err)
	}
	if strings.Join(got, " ") != `d_00*1 d_0001 d_0001:a d_0002 d_0\03` {
		t.Fatalf("entities %q", got)
	}
	// The glob characters of d_00*1 are escaped: it does not match d_0001's keys, nor they it.
	mine, err := EntityKeys(context.Background(), store, "test_core", "d_00*1")
	if err != nil {
		t.Fatal(err)
	}
	if len(mine) != 1 || mine[0] != keys.OnlineKey("test_core", "d_00*1", 1) {
		t.Fatalf("d_00*1: %q", mine)
	}
	owner, _ := EntityKeys(context.Background(), store, "test_core", "d_0001")
	want := []string{keys.OnlineKey("test_core", "d_0001", 1), keys.BucketKey("test_core", "d_0001", 1)}
	if strings.Join(owner, " ") != strings.Join(sortedCopy(want), " ") {
		t.Fatalf("an owner's keys are not its members': %q", owner)
	}
	slash, _ := EntityKeys(context.Background(), store, "test_core", `d_0\03`)
	if len(slash) != 1 {
		t.Fatalf("backslash id: %q", slash)
	}
}

func sortedCopy(in []string) []string {
	out := append([]string(nil), in...)
	sort.Strings(out)
	return out
}

func TestGlobMatch(t *testing.T) {
	cases := []struct {
		pattern, key string
		want         bool
	}{
		{"fl:*", "fl:a:b", true},
		{"fl:*", "xl:a", false},
		{"fl:v:*d_0001*", "fl:v:d_0001", true},
		{"fl:v:*d_0001*", "fl:v:d_0001:2", true},
		{`fl:v:*d_00\*1*`, "fl:v:d_0001", false},
		{`fl:v:*d_00\*1*`, "fl:v:d_00*1", true},
		{"a?c", "abc", true},
		{"a?c", "ac", false},
		{"[abc]x", "bx", true},
		{"[^abc]x", "bx", false},
		{"[a-c]x", "cx", true},
		{"[c-a]x", "bx", true},
		{`[\]]`, "]", true},
		{`\\`, `\`, true},
		{"**a", "xxa", true},
		{"", "", true},
		{"a", "", false},
	}
	for _, c := range cases {
		if got := GlobMatch(c.pattern, c.key); got != c.want {
			t.Errorf("GlobMatch(%q, %q) = %v", c.pattern, c.key, got)
		}
	}
}

func TestClock(t *testing.T) {
	t.Setenv(NowEnv, "2025-11-12T06:00:00Z")
	if !Now().Equal(clockAt) {
		t.Fatal(Now())
	}
	if got, err := ParseInstant("2025-11-12T00:00:00-06:00"); err != nil || !got.Equal(clockAt) {
		t.Fatal(got, err)
	}
	if _, err := ParseInstant("2025-11-12T06:00:00"); err == nil {
		t.Fatal("an instant without a zone is refused")
	}
	t.Setenv(NowEnv, "")
	if time.Since(Now()) > time.Minute {
		t.Fatal("the system clock")
	}
}
