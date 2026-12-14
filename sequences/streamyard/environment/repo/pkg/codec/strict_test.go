package codec

import (
	"bytes"
	"encoding/binary"
	"math/rand"
	"os"
	"strings"
	"testing"

	"github.com/hamba/avro/v2"
)

// The strict walk (strict.go) reads one datum of a writer schema over a body, by the Avro
// specification and independently of the decoder, and reports how many bytes it took. These
// tests write bodies by hand where the encoder would not (blocks with byte sizes, as other
// encoders write arrays and maps) and check it against the encoder's output for random data.

func parse(t testing.TB, text string) avro.Schema {
	t.Helper()
	s, err := avro.ParseWithCache(text, "", &avro.SchemaCache{})
	if err != nil {
		t.Fatal(err)
	}
	return s
}

func shapes(t testing.TB) avro.Schema {
	t.Helper()
	data, err := os.ReadFile("testdata/shapes.avsc")
	if err != nil {
		t.Fatal(err)
	}
	return parse(t, string(data))
}

// zz is Avro's zig-zag varint.
func zz(v int64) []byte {
	b := make([]byte, binary.MaxVarintLen64)
	return b[:binary.PutVarint(b, v)]
}

func str(s string) []byte { return append(zz(int64(len(s))), s...) }

func cat(parts ...[]byte) []byte { return bytes.Join(parts, nil) }

func TestDatumLengthOfPrimitives(t *testing.T) {
	cases := []struct {
		schema string
		body   []byte
	}{
		{`"null"`, nil},
		{`"boolean"`, []byte{1}},
		{`"int"`, zz(-64)},
		{`"long"`, zz(1 << 40)},
		{`"float"`, []byte{0, 0, 0x80, 0x3f}},
		{`"double"`, make([]byte, 8)},
		{`"string"`, str("Lisboa Baixa")},
		{`"bytes"`, cat(zz(3), []byte{0xde, 0xad, 0xbe})},
		{`{"type": "fixed", "name": "F", "size": 4}`, []byte{1, 2, 3, 4}},
		{`{"type": "enum", "name": "E", "symbols": ["A", "B"]}`, zz(1)},
		{`["null", "string"]`, cat(zz(1), str("x"))},
		{`["null", "string"]`, zz(0)},
	}
	for _, c := range cases {
		n, err := datumLength(parse(t, c.schema), c.body)
		if err != nil || n != len(c.body) {
			t.Errorf("%s over % x: %d, %v; want %d", c.schema, c.body, n, err, len(c.body))
		}
	}
}

func TestDatumLengthStopsAtTheDatumsEnd(t *testing.T) {
	s := parse(t, `{"type": "record", "name": "R", "fields": [{"name": "a", "type": "string"}, {"name": "b", "type": "long"}]}`)
	body := cat(str("201"), zz(42))
	n, err := datumLength(s, append(body, 0x10, 0x20))
	if err != nil || n != len(body) {
		t.Fatalf("datumLength with two bytes after = %d, %v; want %d", n, err, len(body))
	}
	if err := checkLength(s, append(body, 0x10)); err == nil || !strings.Contains(err.Error(), "1 bytes after the datum") {
		t.Errorf("checkLength with a trailing byte = %v", err)
	}
	if err := checkLength(s, body); err != nil {
		t.Errorf("checkLength of an exact body = %v", err)
	}
}

func TestDatumLengthReadsBlocksWithByteSizes(t *testing.T) {
	arr := parse(t, `{"type": "array", "items": "string"}`)
	// Two blocks: three items with a count only, then two items with a negative count and the
	// block's size in bytes (as fastavro and Java write when they buffer), then the end.
	items := []string{"SKU-1", "SKU-2", "SKU-3", "SKU-4", "SKU-55"}
	second := cat(str(items[3]), str(items[4]))
	body := cat(zz(3), str(items[0]), str(items[1]), str(items[2]), zz(-2), zz(int64(len(second))), second, zz(0))
	n, err := datumLength(arr, body)
	if err != nil || n != len(body) {
		t.Fatalf("array in sized blocks: %d, %v; want %d", n, err, len(body))
	}
	var got []string
	if err := avro.Unmarshal(arr, body, &got); err != nil || len(got) != 5 {
		t.Fatalf("the decoder reads the same body as %v, %v", got, err)
	}

	m := parse(t, `{"type": "map", "values": "long"}`)
	entries := cat(str("201"), zz(3), str("207"), zz(-9))
	body = cat(zz(-2), zz(int64(len(entries))), entries, zz(0))
	if n, err := datumLength(m, body); err != nil || n != len(body) {
		t.Fatalf("map in a sized block: %d, %v; want %d", n, err, len(body))
	}
	if n, err := datumLength(m, zz(0)); err != nil || n != 1 {
		t.Fatalf("empty map: %d, %v", n, err)
	}
}

func TestDatumLengthRefusesIndexesOutsideTheSchema(t *testing.T) {
	enum := parse(t, `{"type": "enum", "name": "E", "symbols": ["A", "B", "C"]}`)
	for _, i := range []int64{3, 4, -1} {
		if _, err := datumLength(enum, zz(i)); err == nil {
			t.Errorf("enum index %d accepted", i)
		}
	}
	union := parse(t, `["null", "long"]`)
	for _, i := range []int64{2, -1} {
		if _, err := datumLength(union, cat(zz(i), zz(1))); err == nil {
			t.Errorf("union branch %d accepted", i)
		}
	}
}

func TestDatumLengthRefusesImpossibleLengths(t *testing.T) {
	s := parse(t, `"string"`)
	for _, body := range [][]byte{
		zz(-1),                     // a negative length
		cat(zz(10), []byte("abc")), // longer than the body
		zz(1 << 40),                // longer than any body
		{0x80, 0x80, 0x80},         // a varint that never ends
		{0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0x01}, // a varint that overflows
	} {
		if _, err := datumLength(s, body); err == nil {
			t.Errorf("string over % x accepted", body)
		}
	}
}

func TestDatumLengthFollowsNamedReferences(t *testing.T) {
	s := shapes(t)
	value := randomShapes(rand.New(rand.NewSource(1)), 3)
	body, err := avro.Marshal(s, value)
	if err != nil {
		t.Fatal(err)
	}
	if n, err := datumLength(s, body); err != nil || n != len(body) {
		t.Fatalf("shapes with a list of 3 nodes: %d, %v; want %d", n, err, len(body))
	}
}

func TestDatumLengthRefusesNestingDeeperThanItsLimit(t *testing.T) {
	s := parse(t, `{"type": "record", "name": "Node", "fields": [
		{"name": "value", "type": "int"}, {"name": "next", "type": ["null", "Node"]}]}`)
	var body []byte
	for i := 0; i < 40; i++ {
		body = append(body, cat(zz(int64(i)), zz(1))...)
	}
	body = append(body, cat(zz(40), zz(0))...)
	if _, err := datumLength(s, body); err == nil || !strings.Contains(err.Error(), "nested too deep") {
		t.Errorf("a list 41 deep (more than 64 schema levels) = %v, want the depth error", err)
	}
	short := cat(zz(1), zz(1), zz(2), zz(0))
	if n, err := datumLength(s, short); err != nil || n != len(short) {
		t.Errorf("a list 2 deep: %d, %v", n, err)
	}
}

// shapesValue is testdata/shapes.avsc as a Go value for the encoder.
type shapesValue struct {
	Flag    bool             `avro:"flag"`
	Count   int32            `avro:"count"`
	Total   int64            `avro:"total"`
	Ratio   float32          `avro:"ratio"`
	Score   float64          `avro:"score"`
	Label   string           `avro:"label"`
	Blob    []byte           `avro:"blob"`
	Nothing any              `avro:"nothing"`
	Digest  [8]byte          `avro:"digest"`
	Colour  string           `avro:"colour"`
	Maybe   any              `avro:"maybe"`
	Lines   []shapeLine      `avro:"lines"`
	Attrs   map[string]int64 `avro:"attrs"`
	First   *shapeLine       `avro:"first"`
	Next    *shapeNode       `avro:"next"`
}

type shapeLine struct {
	SKU string `avro:"sku"`
	Qty int32  `avro:"qty"`
}

type shapeNode struct {
	Value int32      `avro:"value"`
	Next  *shapeNode `avro:"next"`
}

func randomString(r *rand.Rand) string {
	const letters = "abcdefghijklmnopqrstuvwxyzÄÖÜß0123456789-|"
	rs := []rune(letters)
	n := r.Intn(12)
	out := make([]rune, n)
	for i := range out {
		out[i] = rs[r.Intn(len(rs))]
	}
	return string(out)
}

func randomShapes(r *rand.Rand, depth int) shapesValue {
	v := shapesValue{
		Flag:   r.Intn(2) == 1,
		Count:  int32(r.Intn(1<<20) - 1<<19),
		Total:  r.Int63() - r.Int63(),
		Ratio:  r.Float32(),
		Score:  r.NormFloat64(),
		Label:  randomString(r),
		Blob:   []byte(randomString(r)),
		Colour: []string{"RED", "GREEN", "BLUE"}[r.Intn(3)],
		Attrs:  map[string]int64{},
	}
	r.Read(v.Digest[:])
	switch r.Intn(3) {
	case 1:
		v.Maybe = randomString(r)
	case 2:
		v.Maybe = r.Int63()
	}
	for i := r.Intn(5); i > 0; i-- {
		v.Lines = append(v.Lines, shapeLine{SKU: randomString(r), Qty: int32(r.Intn(100))})
	}
	for i := r.Intn(4); i > 0; i-- {
		v.Attrs[randomString(r)] = r.Int63n(1000) - 500
	}
	if r.Intn(2) == 1 {
		v.First = &shapeLine{SKU: randomString(r), Qty: 1}
	}
	var next *shapeNode
	for i := 0; i < depth; i++ {
		next = &shapeNode{Value: int32(i), Next: next}
	}
	v.Next = next
	return v
}

func TestDatumLengthAgreesWithTheEncoderOnRandomData(t *testing.T) {
	s := shapes(t)
	r := rand.New(rand.NewSource(20260914))
	for i := 0; i < 300; i++ {
		v := randomShapes(r, r.Intn(6))
		body, err := avro.Marshal(s, v)
		if err != nil {
			t.Fatal(err)
		}
		n, err := datumLength(s, body)
		if err != nil || n != len(body) {
			t.Fatalf("datum %d: walked %d of %d bytes, %v", i, n, len(body), err)
		}
		// Every proper prefix is short, and every extension is refused by checkLength.
		for cut := 0; cut < len(body); cut++ {
			if _, err := datumLength(s, body[:cut]); err == nil {
				t.Fatalf("datum %d: a prefix of %d of %d bytes walked without an error", i, cut, len(body))
			}
		}
		if err := checkLength(s, append(append([]byte(nil), body...), byte(r.Intn(256)))); err == nil {
			t.Fatalf("datum %d: a trailing byte was accepted", i)
		}
	}
}

func TestCheckLengthWrapsErrUndecodable(t *testing.T) {
	s := parse(t, `"string"`)
	for _, body := range [][]byte{zz(5), append(str("ok"), 0)} {
		err := checkLength(s, body)
		if err == nil || !strings.HasPrefix(err.Error(), ErrUndecodable.Error()) {
			t.Errorf("checkLength(% x) = %v, want it to start with %q", body, err, ErrUndecodable)
		}
	}
}
