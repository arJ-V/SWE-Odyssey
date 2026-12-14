package codec_test

import (
	"bytes"
	"context"
	"encoding/binary"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"testing"
	"time"

	"streamyard/pkg/codec"
)

// The wire format and decoding through Reader (ADR 0001): a magic byte, a 4-byte schema id, the
// Avro body; a Reader resolves each writer schema against its reader once, and walks every body
// against its writer schema before decoding it. The contracts are testdata/pricing (see its
// README): v1 and v2 resolve against the reader, v3 does not.

func schema(t testing.TB, name string) string {
	t.Helper()
	data, err := os.ReadFile(filepath.Join("testdata", name))
	if err != nil {
		t.Fatal(err)
	}
	return string(data)
}

// source is a SchemaSource over a map, counting lookups, with an outage switch.
type source struct {
	mu      sync.Mutex
	schemas map[int]string
	calls   map[int]int
	down    error
}

func newSource(schemas map[int]string) *source {
	return &source{schemas: schemas, calls: map[int]int{}}
}

func (s *source) SchemaByID(_ context.Context, id int) (string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.calls[id]++
	if s.down != nil {
		return "", s.down
	}
	text, ok := s.schemas[id]
	if !ok {
		return "", fmt.Errorf("registry: Schema %d not found (HTTP 404, code 40403)", id)
	}
	return text, nil
}

func (s *source) setDown(err error) {
	s.mu.Lock()
	s.down = err
	s.mu.Unlock()
}

func (s *source) callsOf(id int) int {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.calls[id]
}

// priceChange is the reader's generated shape (what gen/avro would write for reader.avsc).
type priceChange struct {
	StoreID    string    `avro:"store_id"`
	SKU        string    `avro:"sku"`
	PriceMinor int64     `avro:"price_minor"`
	Currency   string    `avro:"currency"`
	Reason     string    `avro:"reason"`
	ChangedAt  time.Time `avro:"changed_at"`
	Channel    string    `avro:"channel"`
}

// Writer ids of the test registry.
const (
	idV1 = 11
	idV2 = 12
	idV3 = 13
)

func registry(t testing.TB) *source {
	return newSource(map[int]string{
		idV1: schema(t, "pricing/v1.avsc"),
		idV2: schema(t, "pricing/v2.avsc"),
		idV3: schema(t, "pricing/v3.avsc"),
	})
}

var changedAt = time.Date(2026, 9, 14, 8, 30, 0, 0, time.UTC)

func v1Value(t testing.TB, store string, price int64) []byte {
	t.Helper()
	v, err := codec.EncodeGeneric(idV1, schema(t, "pricing/v1.avsc"), map[string]any{
		"store_id": store, "sku": "SKU-1001", "price_minor": price, "currency": "EUR",
		"reason": "MARKDOWN", "changed_at": changedAt,
	})
	if err != nil {
		t.Fatal(err)
	}
	return v
}

func v2Value(t testing.TB, store string, price int64, reason string) []byte {
	t.Helper()
	note := "end of season"
	prev := int64(1299)
	v, err := codec.EncodeGeneric(idV2, schema(t, "pricing/v2.avsc"), map[string]any{
		"store_id": store, "sku": "SKU-2002", "price_minor": price, "previous_minor": &prev, "currency": "GBP",
		"reason": reason, "changed_at": changedAt, "note": &note, "tags": []string{"clearance", "aisle-4"},
	})
	if err != nil {
		t.Fatal(err)
	}
	return v
}

func v3Value(t testing.TB) []byte {
	t.Helper()
	v, err := codec.EncodeGeneric(idV3, schema(t, "pricing/v3.avsc"), map[string]any{
		"store_id": "212", "sku": "SKU-3003", "price_minor": "12.99", "currency": "EUR",
		"reason": "CORRECTION", "changed_at": changedAt,
	})
	if err != nil {
		t.Fatal(err)
	}
	return v
}

func newReader(t testing.TB, src codec.SchemaSource) *codec.Reader[priceChange] {
	t.Helper()
	r, err := codec.NewReader[priceChange](schema(t, "pricing/reader.avsc"), codec.NewWriters(src))
	if err != nil {
		t.Fatal(err)
	}
	return r
}

func TestJoinWritesTheWireFormat(t *testing.T) {
	v := codec.Join(0x01020304, []byte{0xAA, 0xBB})
	want := []byte{codec.Magic, 0x01, 0x02, 0x03, 0x04, 0xAA, 0xBB}
	if !bytes.Equal(v, want) {
		t.Fatalf("Join = % x, want % x", v, want)
	}
	if codec.HeaderLen != 5 || codec.Magic != 0 {
		t.Fatalf("header %d bytes, magic %d: the Confluent wire format is a zero byte and a 4-byte id", codec.HeaderLen, codec.Magic)
	}
}

func TestSplitReturnsTheIdAndBody(t *testing.T) {
	for _, id := range []int{1, 46, 255, 256, 65_536, 1<<31 - 1} {
		body := []byte(fmt.Sprintf("body of %d", id))
		gotID, gotBody, err := codec.Split(codec.Join(id, body))
		if err != nil || gotID != id || !bytes.Equal(gotBody, body) {
			t.Errorf("Split(Join(%d, ...)) = %d, %q, %v", id, gotID, gotBody, err)
		}
	}
	// The id is big-endian.
	id, _, _ := codec.Split([]byte{0, 0, 0, 1, 0})
	if id != 256 {
		t.Errorf("id of 00 00 00 01 00 = %d, want 256", id)
	}
	// A header with an empty body is a header: the body's own check decides.
	if _, body, err := codec.Split([]byte{0, 0, 0, 0, 9}); err != nil || len(body) != 0 {
		t.Errorf("Split of a bare header = %q, %v", body, err)
	}
}

func TestSplitOfATombstone(t *testing.T) {
	_, _, err := codec.Split(nil)
	if !errors.Is(err, codec.ErrTombstone) {
		t.Fatalf("Split(nil) = %v, want ErrTombstone", err)
	}
	if codec.IsDecodeError(err) {
		t.Error("a tombstone is a deletion, not a decode error")
	}
}

func TestSplitRefusesAValueWithoutTheHeader(t *testing.T) {
	for _, v := range [][]byte{
		{},
		{0, 0, 0},
		{1, 0, 0, 0, 7, 2},
		[]byte(`{"store":"201","sku":"SKU-1001"}`),
	} {
		_, _, err := codec.Split(v)
		var de *codec.DecodeError
		if !errors.As(err, &de) || de.Stage != "header" {
			t.Errorf("Split(% x) = %v, want a DecodeError at stage header", v, err)
			continue
		}
		if !errors.Is(err, codec.ErrNotAvro) {
			t.Errorf("Split(% x): %v does not wrap ErrNotAvro", v, err)
		}
		if !codec.IsDecodeError(err) {
			t.Errorf("IsDecodeError(%v) = false, want true (it fails every time)", err)
		}
	}
}

func TestReaderDecodesEachWriterVersionIntoTheReadersShape(t *testing.T) {
	src := registry(t)
	r := newReader(t, src)
	ctx := context.Background()

	got, meta, err := r.Decode(ctx, v1Value(t, "201", 999))
	if err != nil {
		t.Fatal(err)
	}
	want := priceChange{StoreID: "201", SKU: "SKU-1001", PriceMinor: 999, Currency: "EUR", Reason: "MARKDOWN",
		ChangedAt: changedAt, Channel: "STORE"}
	if !got.ChangedAt.Equal(want.ChangedAt) {
		t.Errorf("changed_at %v, want %v", got.ChangedAt, want.ChangedAt)
	}
	got.ChangedAt = want.ChangedAt
	if got != want {
		t.Errorf("v1 decoded as %+v, want %+v (channel from the reader's default)", got, want)
	}
	if meta.WriterID != idV1 {
		t.Errorf("meta writer id %d, want %d", meta.WriterID, idV1)
	}

	got, meta, err = r.Decode(ctx, v2Value(t, "207", 1099, "PROMOTION"))
	if err != nil {
		t.Fatalf("v2: %v (the writer's extra fields must be skipped)", err)
	}
	if got.StoreID != "207" || got.PriceMinor != 1099 || got.Currency != "GBP" || got.Channel != "STORE" {
		t.Errorf("v2 decoded as %+v", got)
	}
	if meta.WriterID != idV2 {
		t.Errorf("meta writer id %d, want %d", meta.WriterID, idV2)
	}
}

func TestReaderMatchesEnumSymbolsByName(t *testing.T) {
	r := newReader(t, registry(t))
	// v2 lists the symbols in another order: indexes differ, names match.
	for _, reason := range []string{"MARKDOWN", "PROMOTION", "CORRECTION"} {
		got, _, err := r.Decode(context.Background(), v2Value(t, "209", 500, reason))
		if err != nil {
			t.Fatal(err)
		}
		if got.Reason != reason {
			t.Errorf("v2 reason %s decoded as %s", reason, got.Reason)
		}
	}
}

func TestWritersFetchEachSchemaOnce(t *testing.T) {
	src := registry(t)
	writers := codec.NewWriters(src)
	a, err := codec.NewReader[priceChange](schema(t, "pricing/reader.avsc"), writers)
	if err != nil {
		t.Fatal(err)
	}
	b, err := codec.NewReader[priceChange](schema(t, "pricing/reader.avsc"), writers)
	if err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	for i := 0; i < 20; i++ {
		for _, r := range []*codec.Reader[priceChange]{a, b} {
			if _, _, err := r.Decode(ctx, v1Value(t, "201", int64(i))); err != nil {
				t.Fatal(err)
			}
			if _, _, err := r.Decode(ctx, v2Value(t, "201", int64(i), "MARKDOWN")); err != nil {
				t.Fatal(err)
			}
		}
	}
	if src.callsOf(idV1) != 1 || src.callsOf(idV2) != 1 {
		t.Errorf("schema lookups: v1 %d, v2 %d; want one each for the process", src.callsOf(idV1), src.callsOf(idV2))
	}
	s, err := writers.Get(ctx, idV2)
	if err != nil || s == nil {
		t.Fatalf("Writers.Get(%d) = %v, %v", idV2, s, err)
	}
}

func TestAWriterThatDoesNotResolveFailsEveryRecordOfIt(t *testing.T) {
	src := registry(t)
	r := newReader(t, src)
	ctx := context.Background()
	for i := 0; i < 3; i++ {
		_, meta, err := r.Decode(ctx, v3Value(t))
		var de *codec.DecodeError
		if !errors.As(err, &de) || de.Stage != "resolve" {
			t.Fatalf("decode of a v3 record = %v, want a DecodeError at stage resolve", err)
		}
		if de.WriterID != idV3 || meta.WriterID != idV3 {
			t.Errorf("error names writer %d (meta %d), want %d", de.WriterID, meta.WriterID, idV3)
		}
		if !codec.IsDecodeError(err) {
			t.Error("a resolution failure is a property of the writer schema: IsDecodeError must be true")
		}
	}
	if n := src.callsOf(idV3); n != 1 {
		t.Errorf("v3 fetched %d times; a failed resolution is cached with its writer", n)
	}
	// Other writers are unaffected.
	if _, _, err := r.Decode(ctx, v1Value(t, "201", 1)); err != nil {
		t.Errorf("v1 after a v3 failure: %v", err)
	}
}

func TestARegistryOutageIsNotADecodeErrorAndIsNotCached(t *testing.T) {
	src := registry(t)
	r := newReader(t, src)
	ctx := context.Background()
	src.setDown(errors.New("registry GET /schemas/ids/11: dial tcp: connection refused"))
	_, meta, err := r.Decode(ctx, v1Value(t, "201", 100))
	var de *codec.DecodeError
	if !errors.As(err, &de) || de.Stage != "schema" {
		t.Fatalf("decode during an outage = %v, want a DecodeError at stage schema", err)
	}
	if meta.WriterID != idV1 {
		t.Errorf("meta writer id %d during an outage, want %d", meta.WriterID, idV1)
	}
	if codec.IsDecodeError(err) {
		t.Error("IsDecodeError(outage) = true; an outage passes, the record is fine")
	}
	src.setDown(nil)
	if _, _, err := r.Decode(ctx, v1Value(t, "201", 100)); err != nil {
		t.Fatalf("decode after the registry came back: %v (an outage must not be cached)", err)
	}
	if n := src.callsOf(idV1); n != 2 {
		t.Errorf("v1 fetched %d times, want 2 (the failed fetch and the one after)", n)
	}
}

func TestDecodeRefusesBytesAfterTheDatum(t *testing.T) {
	r := newReader(t, registry(t))
	v := append(v1Value(t, "201", 100), 0x02, 0x00)
	_, _, err := r.Decode(context.Background(), v)
	var de *codec.DecodeError
	if !errors.As(err, &de) || de.Stage != "length" {
		t.Fatalf("decode with two trailing bytes = %v, want a DecodeError at stage length", err)
	}
	if !errors.Is(err, codec.ErrUndecodable) {
		t.Errorf("%v does not wrap ErrUndecodable", err)
	}
	if !codec.IsDecodeError(err) {
		t.Error("IsDecodeError = false for a body longer than its datum")
	}
}

func TestDecodeRefusesEveryShortBody(t *testing.T) {
	r := newReader(t, registry(t))
	for _, full := range [][]byte{v1Value(t, "221", 4599), v2Value(t, "221", 4599, "CORRECTION")} {
		body := full[codec.HeaderLen:]
		for n := 0; n < len(body); n++ {
			v := append(append([]byte(nil), full[:codec.HeaderLen]...), body[:n]...)
			_, _, err := r.Decode(context.Background(), v)
			if err == nil {
				t.Errorf("a body of %d of its %d bytes decoded without an error", n, len(body))
				continue
			}
			if !codec.IsDecodeError(err) {
				t.Errorf("short body (%d of %d bytes): %v is not a decode error", n, len(body), err)
			}
			if !errors.Is(err, codec.ErrUndecodable) {
				t.Errorf("short body (%d of %d bytes): %v does not wrap ErrUndecodable", n, len(body), err)
			}
		}
	}
}

func TestDecodeErrorMessagesNameTheWriter(t *testing.T) {
	err := &codec.DecodeError{WriterID: 12, Stage: "length", Err: codec.ErrUndecodable}
	if got := err.Error(); got != "decode (writer schema id 12): length: undecodable" {
		t.Errorf("Error() = %q", got)
	}
	err = &codec.DecodeError{Stage: "header", Err: codec.ErrNotAvro}
	if got := err.Error(); got != "decode: header: not Avro (no magic byte)" {
		t.Errorf("Error() = %q", got)
	}
	if !errors.Is(fmt.Errorf("handler: %w", err), codec.ErrNotAvro) {
		t.Error("a wrapped DecodeError must unwrap to its cause")
	}
}

func TestIsDecodeErrorOfOtherErrors(t *testing.T) {
	for _, err := range []error{nil, errors.New("boom"), context.Canceled, codec.ErrUndecodable} {
		if codec.IsDecodeError(err) {
			t.Errorf("IsDecodeError(%v) = true; only a DecodeError not at stage schema is", err)
		}
	}
}

func TestNewReaderRefusesABadSchema(t *testing.T) {
	if _, err := codec.NewReader[priceChange](`{"type": "record", "name": "X", "fields": [{"name": "a"}]}`, codec.NewWriters(registry(t))); err == nil {
		t.Fatal("NewReader of a field without a type = nil error")
	}
}

func TestWriterEncodesTheWireFormat(t *testing.T) {
	type v1 struct {
		StoreID    string    `avro:"store_id"`
		SKU        string    `avro:"sku"`
		PriceMinor int64     `avro:"price_minor"`
		Currency   string    `avro:"currency"`
		Reason     string    `avro:"reason"`
		ChangedAt  time.Time `avro:"changed_at"`
	}
	w, err := codec.NewWriter[v1](idV1, schema(t, "pricing/v1.avsc"))
	if err != nil {
		t.Fatal(err)
	}
	in := v1{StoreID: "905", SKU: "SKU-9", PriceMinor: 250, Currency: "EUR", Reason: "CORRECTION", ChangedAt: changedAt}
	value, err := w.Encode(in)
	if err != nil {
		t.Fatal(err)
	}
	if value[0] != codec.Magic || binary.BigEndian.Uint32(value[1:5]) != idV1 {
		t.Fatalf("header % x, want magic and id %d", value[:5], idV1)
	}
	got, _, err := newReader(t, registry(t)).Decode(context.Background(), value)
	if err != nil {
		t.Fatal(err)
	}
	if got.StoreID != "905" || got.PriceMinor != 250 || got.Reason != "CORRECTION" || !got.ChangedAt.Equal(changedAt) {
		t.Errorf("round trip gave %+v", got)
	}
	// The typed and the generic encoder write the same bytes for the same datum.
	generic, err := codec.EncodeGeneric(idV1, schema(t, "pricing/v1.avsc"), map[string]any{
		"store_id": "905", "sku": "SKU-9", "price_minor": int64(250), "currency": "EUR",
		"reason": "CORRECTION", "changed_at": changedAt,
	})
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(generic, value) {
		t.Errorf("typed % x, generic % x", value, generic)
	}
}

func TestEncodeGenericRefusesAValueTheSchemaCannotHold(t *testing.T) {
	_, err := codec.EncodeGeneric(idV1, schema(t, "pricing/v1.avsc"), map[string]any{"store_id": "201"})
	if err == nil {
		t.Fatal("EncodeGeneric of a record missing required fields = nil error")
	}
	if _, err := codec.EncodeGeneric(idV1, `{"type":`, nil); err == nil {
		t.Fatal("EncodeGeneric with an unparseable schema = nil error")
	}
}

func TestDecodeWithWriterShowsTheWritersOwnFields(t *testing.T) {
	writers := codec.NewWriters(registry(t))
	got, id, err := codec.DecodeWithWriter(context.Background(), writers, v2Value(t, "201", 1, "MARKDOWN"))
	if err != nil {
		t.Fatal(err)
	}
	if id != idV2 {
		t.Errorf("id %d, want %d", id, idV2)
	}
	m, ok := got.(map[string]any)
	if !ok {
		t.Fatalf("decoded %T, want a map", got)
	}
	for _, f := range []string{"note", "tags", "previous_minor"} {
		if _, ok := m[f]; !ok {
			t.Errorf("field %s missing: display decoding uses the writer's schema, not a reader", f)
		}
	}
	// The strict walk applies here too.
	_, _, err = codec.DecodeWithWriter(context.Background(), writers, append(v1Value(t, "201", 1), 0))
	if !errors.Is(err, codec.ErrUndecodable) {
		t.Errorf("DecodeWithWriter with a trailing byte = %v, want ErrUndecodable", err)
	}
	if _, _, err := codec.DecodeWithWriter(context.Background(), writers, nil); !errors.Is(err, codec.ErrTombstone) {
		t.Errorf("DecodeWithWriter(nil) = %v, want ErrTombstone", err)
	}
}

func TestReaderIsSafeForConcurrentUse(t *testing.T) {
	src := registry(t)
	r := newReader(t, src)
	values := [][]byte{v1Value(t, "201", 1), v2Value(t, "207", 2, "PROMOTION"), v3Value(t)}
	var wg sync.WaitGroup
	errs := make(chan error, 64)
	for g := 0; g < 16; g++ {
		wg.Add(1)
		go func(g int) {
			defer wg.Done()
			for i := 0; i < 50; i++ {
				v := values[(g+i)%len(values)]
				_, meta, err := r.Decode(context.Background(), v)
				if meta.WriterID == idV3 {
					if err == nil {
						errs <- errors.New("v3 decoded")
					}
					continue
				}
				if err != nil {
					errs <- err
				}
			}
		}(g)
	}
	wg.Wait()
	close(errs)
	for err := range errs {
		t.Error(err)
	}
	for _, id := range []int{idV1, idV2, idV3} {
		if n := src.callsOf(id); n < 1 || n > 16 {
			t.Errorf("writer %d fetched %d times", id, n)
		}
	}
}
