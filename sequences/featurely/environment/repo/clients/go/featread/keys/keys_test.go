package keys

import (
	"encoding/json"
	"strings"
	"testing"
)

// The vectors here are the encoder's documented shapes on made-up ids; the shared golden vectors
// (registry/key_vectors.yaml) are checked by `featctl validate` through cmd/featread-vectors.

func TestBuilders(t *testing.T) {
	cases := []struct{ got, want string }{
		{OnlineKey("customer_core", "d_0001", 1), "fl:customer_core:d_0001"},
		{OnlineKey("customer_core", "d_0001:3", 1), "fl:customer_core:d_0001:3"},
		{BucketKey("zone_demand", "z_test_01", 1), "fl:st:zone_demand:z_test_01"},
		{StateKey("cursor", "orders"), "fl:_sys:cursor:orders"},
		{StateKey("key_format"), "fl:_sys:key_format"},
		{StateKey("built", "zone_orders_today@1"), "fl:_sys:built:zone_orders_today@1"},
		{ValueField("customer_sessions_30d"), "customer_sessions_30d"},
		{CounterField("zone_orders_today", "20251110", "count"), "zone_orders_today|20251110|count"},
	}
	for i, c := range cases {
		if c.got != c.want {
			t.Errorf("case %d: got %q, want %q", i, c.got, c.want)
		}
	}
}

func TestParseCounterField(t *testing.T) {
	f, d, in, ok := ParseCounterField("zone_orders_today|20251110|count")
	if !ok || f != "zone_orders_today" || d != "20251110" || in != "count" {
		t.Fatalf("got %q %q %q %v", f, d, in, ok)
	}
	for _, field := range []string{"customer_sessions_30d", "_ts", "a|b", "a|b|c|d", ""} {
		if _, _, _, ok := ParseCounterField(field); ok {
			t.Errorf("%q parsed as a counter field", field)
		}
	}
}

func TestDecodeKey(t *testing.T) {
	cases := []struct {
		key  string
		ok   bool
		want Decoded
	}{
		{"fl:customer_core:d_0001", true, Decoded{Kind: KindValues, View: "customer_core", Entity: "d_0001", Version: 1}},
		{"fl:customer_core:d_0001:a", true, Decoded{Kind: KindValues, View: "customer_core", Entity: "d_0001:a", Version: 1}},
		{"fl:st:zone_demand:z_test_01", true, Decoded{Kind: KindCounters, View: "zone_demand", Entity: "z_test_01", Version: 1}},
		{"fl:st:zone_demand:a:b:c", true, Decoded{Kind: KindCounters, View: "zone_demand", Entity: "a:b:c", Version: 1}},
		{"fl:_sys:cursor:orders", true, Decoded{Kind: KindSystem, Parts: []string{"cursor", "orders"}}},
		{"fl:_sys", true, Decoded{Kind: KindSystem, Parts: []string{}}},
		{"fl:st:zone_demand", false, Decoded{}},
		{"fl:customer_core", false, Decoded{}},
		{"fl", false, Decoded{}},
		{"other:customer_core:d_0001", false, Decoded{}},
		{"", false, Decoded{}},
	}
	for _, c := range cases {
		got, ok := DecodeKey(c.key)
		if ok != c.ok {
			t.Errorf("%q: ok %v, want %v", c.key, ok, c.ok)
			continue
		}
		if !ok {
			continue
		}
		if got.Kind != c.want.Kind || got.View != c.want.View || got.Entity != c.want.Entity ||
			got.Version != c.want.Version || strings.Join(got.Parts, ",") != strings.Join(c.want.Parts, ",") {
			t.Errorf("%q: got %+v, want %+v", c.key, got, c.want)
		}
	}
}

func TestBuildRoundTrip(t *testing.T) {
	for _, id := range []string{"d_0001", "d_0001:a", "we*ird?[id]", `back\slash`, "ünï"} {
		for _, key := range []string{OnlineKey("customer_core", id, 1), BucketKey("customer_core", id, 1)} {
			d, ok := DecodeKey(key)
			if !ok || d.Entity != id {
				t.Fatalf("%q: decoded %+v %v", key, d, ok)
			}
			if back, ok := Build(d); !ok || back != key {
				t.Errorf("%q: built back %q", key, back)
			}
		}
	}
	if _, ok := Build(Decoded{Kind: KindSystem}); ok {
		t.Error("a system key has no build")
	}
}

func TestGlobEscape(t *testing.T) {
	cases := map[string]string{
		"d_0001":       "d_0001",
		"a*b":          `a\*b`,
		"a?b":          `a\?b`,
		"[x]":          `\[x\]`,
		`a\b`:          `a\\b`,
		"d_0001:2":     "d_0001:2",
		"\xffraw\xfe*": "\xffraw\xfe\\*",
	}
	for in, want := range cases {
		if got := GlobEscape(in); got != want {
			t.Errorf("GlobEscape(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestPatterns(t *testing.T) {
	got := ViewPatterns("customer_core")
	want := []string{"fl:customer_core:*", "fl:st:customer_core:*"}
	if strings.Join(got, " ") != strings.Join(want, " ") {
		t.Fatalf("ViewPatterns: %v", got)
	}
	got = EntityPatterns("customer_core", "d_*1")
	want = []string{`fl:customer_core:*d_\*1*`, `fl:st:customer_core:*d_\*1*`}
	if strings.Join(got, " ") != strings.Join(want, " ") {
		t.Fatalf("EntityPatterns: %v", got)
	}
	if StorePattern() != "fl:*" {
		t.Fatal(StorePattern())
	}
}

func TestSlotOf(t *testing.T) {
	batch, ok := SlotOf(SlotRequest{Name: "customer_sessions_30d", Version: 1, View: "customer_core", Mode: "batch", Online: true})
	if !ok {
		t.Fatal("an online batch version has a slot")
	}
	want := Slot{
		PartValue:  {"fl:customer_core:{entity}", "customer_sessions_30d"},
		PartCutoff: {"fl:customer_core:{entity}", "_ts"},
	}
	if !batch.Equal(want) {
		t.Fatalf("batch slot %v", batch)
	}
	stream, ok := SlotOf(SlotRequest{Name: "zone_orders_today", Version: 1, View: "zone_demand", Mode: "streaming", Online: true, Inputs: []string{"count"}})
	if !ok || !stream.Equal(Slot{PartCounters: {"fl:st:zone_demand:{entity}", "zone_orders_today|{day}|{input}"}}) {
		t.Fatalf("streaming slot %v", stream)
	}
	if _, ok := SlotOf(SlotRequest{Name: "x", Version: 1, View: "customer_core", Mode: "batch"}); ok {
		t.Fatal("an offline version has no slot")
	}
}

func TestSlotJSONAndFill(t *testing.T) {
	s, _ := SlotOf(SlotRequest{Name: "customer_refunds_90d", Version: 1, View: "customer_refunds", Mode: "batch", Online: true})
	raw, err := json.Marshal(s)
	if err != nil {
		t.Fatal(err)
	}
	if string(raw) != `{"cutoff":["fl:customer_refunds:{entity}","_ts"],"value":["fl:customer_refunds:{entity}","customer_refunds_90d"]}` {
		t.Fatalf("json %s", raw)
	}
	var back Slot
	if err := json.Unmarshal(raw, &back); err != nil || !back.Equal(s) {
		t.Fatalf("round trip %v %v", back, err)
	}
	key, field := Template{"fl:st:zone_demand:{entity}", "zone_orders_today|{day}|{input}"}.Fill("z_test_01", "20251110", "count")
	if key != "fl:st:zone_demand:z_test_01" || field != "zone_orders_today|20251110|count" {
		t.Fatalf("fill %q %q", key, field)
	}
	if s.String() != "cutoff fl:customer_refunds:{entity} _ts; value fl:customer_refunds:{entity} customer_refunds_90d" {
		t.Fatalf("string %q", s.String())
	}
}

// Ids that hold the placeholder text are bound once: the substitution does not rescan its output.
func TestFillDoesNotRescan(t *testing.T) {
	key, _ := Template{"fl:v:{entity}", "f"}.Fill("{day}", "20251110", "")
	if key != "fl:v:{day}" {
		t.Fatalf("got %q", key)
	}
}
