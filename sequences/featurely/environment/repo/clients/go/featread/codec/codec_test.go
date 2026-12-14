package codec

import (
	"encoding/hex"
	"encoding/json"
	"errors"
	"math"
	"testing"
)

func TestEncode(t *testing.T) {
	cases := []struct {
		value any
		dtype string
		hex   string
	}{
		{int64(12), "int", "49000000000000000c"},
		{-1, "int", "49ffffffffffffffff"},
		{json.Number("9400"), "money", "4d00000000000024b8"},
		{4150.0, "float64", "4640b0360000000000"},
		{0.25, "float64", "463fd0000000000000"},
		{true, "bool", "4201"},
		{false, "bool", "4200"},
		{"z_test_01", "string", "537a5f746573745f3031"},
		{"", "string", "53"},
		{nil, "int", "4e"},
		{nil, "string", "4e"},
	}
	for _, c := range cases {
		got, err := Encode(c.value, c.dtype)
		if err != nil {
			t.Fatalf("Encode(%v, %s): %v", c.value, c.dtype, err)
		}
		if hex.EncodeToString(got) != c.hex {
			t.Errorf("Encode(%v, %s) = %x, want %s", c.value, c.dtype, got, c.hex)
		}
	}
	if _, err := Encode(1, "decimal"); err == nil {
		t.Error("an unknown dtype is refused")
	}
}

func TestDecode(t *testing.T) {
	cases := []struct {
		hex  string
		want any
	}{
		{"49000000000000000c", int64(12)},
		{"49ffffffffffffffff", int64(-1)},
		{"4d00000000000024b8", int64(9400)},
		{"4640b0360000000000", 4150.0},
		{"4201", true},
		{"4200", false},
		{"4202", false},
		{"537a5f746573745f3031", "z_test_01"},
		{"53c3bc", "ü"},
		{"4e", nil},
	}
	for _, c := range cases {
		raw, _ := hex.DecodeString(c.hex)
		got, err := Decode(raw)
		if err != nil {
			t.Fatalf("%s: %v", c.hex, err)
		}
		if got.Any() != c.want {
			t.Errorf("%s: got %#v, want %#v", c.hex, got.Any(), c.want)
		}
	}
	if v, err := Decode(nil); err != nil || !v.IsMissing() {
		t.Error("an absent field is missing")
	}
	for _, bad := range []string{"", "58", "4900", "46000000"} {
		raw, _ := hex.DecodeString(bad)
		if _, err := Decode(raw); !errors.Is(err, ErrNotCodec) {
			t.Errorf("%q: %v", bad, err)
		}
	}
}

func TestRoundTrip(t *testing.T) {
	for _, f := range []float64{0, -0.5, 1e-7, 123456.789, math.MaxFloat64, math.SmallestNonzeroFloat64} {
		raw, _ := Encode(f, "float64")
		v, err := Decode(raw)
		if err != nil || v.Float != f {
			t.Errorf("%v: %v %v", f, v, err)
		}
	}
	for _, n := range []int64{0, 1, -1, math.MaxInt64, math.MinInt64} {
		raw := EncodeInt(TagMoney, n)
		v, err := Decode(raw)
		if err != nil || v.Int != n || v.Tag != TagMoney {
			t.Errorf("%v: %v %v", n, v, err)
		}
	}
}

func TestJSONAndString(t *testing.T) {
	cases := []struct {
		v          Value
		json, repr string
	}{
		{Value{Tag: TagFloat, Float: 4150}, "4150.0", "4150.0"},
		{Value{Tag: TagFloat, Float: 1e16}, "1e+16", "1e+16"},
		{Value{Tag: TagFloat, Float: 1e-5}, "1e-05", "1e-05"},
		{Value{Tag: TagFloat, Float: 0.0001}, "0.0001", "0.0001"},
		{Value{Tag: TagInt, Int: 7}, "7", "7"},
		{Value{Tag: TagBool, Bool: true}, "true", "True"},
		{Value{Tag: TagString, Str: "a"}, `"a"`, `"a"`},
		{Missing, "null", "None"},
	}
	for _, c := range cases {
		raw, err := json.Marshal(c.v)
		if err != nil || string(raw) != c.json {
			t.Errorf("%+v: json %s %v, want %s", c.v, raw, err, c.json)
		}
		if c.v.String() != c.repr {
			t.Errorf("%+v: repr %s, want %s", c.v, c.v.String(), c.repr)
		}
	}
}

func TestTagFor(t *testing.T) {
	for dtype, want := range map[string]string{"int": "I", "float64": "F", "money": "M", "bool": "B", "string": "S"} {
		if got, ok := TagFor(dtype); !ok || got != want {
			t.Errorf("%s: %q %v", dtype, got, ok)
		}
	}
	if _, ok := TagFor("decimal"); ok {
		t.Error("decimal has no tag")
	}
}

func TestParseCounter(t *testing.T) {
	if n, err := ParseCounter([]byte("-3")); err != nil || n != -3 {
		t.Fatal(n, err)
	}
	if _, err := ParseCounter([]byte("I\x00")); err == nil {
		t.Fatal("a codec value is not a counter")
	}
}
