// Package codec is the only place records are decoded and encoded (ADR 0001, gate rule
// H1-decode-path).
//
// Values are in the Confluent wire format: a zero magic byte, the 4-byte big-endian id of the
// writer schema in the registry, then the Avro body. A consumer decodes through a Reader[T]
// built from the generated reader schema of its contract (gen/avro/...): for every writer id the
// Reader fetches the writer schema once and resolves it against the reader schema (Avro schema
// resolution: defaults for fields the writer lacks, writer fields the reader lacks skipped, enum
// symbols matched by name). A writer schema that does not resolve fails every record written
// with it, with the resolution error.
//
// Decoding is strict: the body must be exactly one datum of the writer schema. The Avro library
// accepts some short bodies and ignores trailing bytes, so every body is first walked against its
// writer schema (strict.go): ErrUndecodable when it is short or longer than its datum.
package codec

import (
	"bytes"
	"context"
	"encoding/binary"
	"errors"
	"fmt"
	"sync"

	"github.com/hamba/avro/v2"
)

// Magic is the first byte of every wire-format value.
const Magic byte = 0

// HeaderLen is the length of the wire-format header (magic byte and schema id).
const HeaderLen = 5

var (
	// ErrNotAvro is a value without the wire-format header.
	ErrNotAvro = errors.New("not Avro (no magic byte)")
	// ErrUndecodable is a body that is not exactly one datum of its writer schema.
	ErrUndecodable = errors.New("undecodable")
	// ErrTombstone is a nil value (a deletion on a compacted topic).
	ErrTombstone = errors.New("tombstone")
)

// DecodeError says why a value could not be decoded, and with which writer schema.
type DecodeError struct {
	WriterID int
	Stage    string // header, schema, resolve, body, length
	Err      error
}

func (e *DecodeError) Error() string {
	if e.WriterID > 0 {
		return fmt.Sprintf("decode (writer schema id %d): %s: %v", e.WriterID, e.Stage, e.Err)
	}
	return fmt.Sprintf("decode: %s: %v", e.Stage, e.Err)
}

func (e *DecodeError) Unwrap() error { return e.Err }

// Split returns the writer schema id and the Avro body of a wire-format value.
func Split(value []byte) (int, []byte, error) {
	if value == nil {
		return 0, nil, ErrTombstone
	}
	if len(value) < HeaderLen || value[0] != Magic {
		return 0, nil, &DecodeError{Stage: "header", Err: ErrNotAvro}
	}
	return int(binary.BigEndian.Uint32(value[1:HeaderLen])), value[HeaderLen:], nil
}

// Join builds a wire-format value.
func Join(id int, body []byte) []byte {
	out := make([]byte, HeaderLen, HeaderLen+len(body))
	binary.BigEndian.PutUint32(out[1:], uint32(id))
	return append(out, body...)
}

// SchemaSource returns the text of a writer schema by its global id (the registry client).
type SchemaSource interface {
	SchemaByID(ctx context.Context, id int) (string, error)
}

// Writers caches parsed writer schemas by id. One is shared per process.
type Writers struct {
	src   SchemaSource
	mu    sync.Mutex
	cache map[int]avro.Schema
	names *avro.SchemaCache
}

// NewWriters returns a writer-schema cache over a source.
func NewWriters(src SchemaSource) *Writers {
	return &Writers{src: src, cache: map[int]avro.Schema{}, names: &avro.SchemaCache{}}
}

// Get returns the parsed writer schema of an id.
func (w *Writers) Get(ctx context.Context, id int) (avro.Schema, error) {
	w.mu.Lock()
	s, ok := w.cache[id]
	w.mu.Unlock()
	if ok {
		return s, nil
	}
	text, err := w.src.SchemaByID(ctx, id)
	if err != nil {
		return nil, err
	}
	// Each writer schema is parsed in a cache of its own: two versions of a contract name the
	// same records.
	s, err = avro.ParseWithCache(text, "", &avro.SchemaCache{})
	if err != nil {
		return nil, err
	}
	w.mu.Lock()
	w.cache[id] = s
	w.mu.Unlock()
	return s, nil
}

// Meta is what a decode learned besides the datum.
type Meta struct {
	WriterID int
}

type resolution struct {
	writer   avro.Schema
	resolved avro.Schema
	err      error
}

// Reader decodes values of one contract into T, the generated type of its reader schema.
type Reader[T any] struct {
	reader  avro.Schema
	writers *Writers
	mu      sync.Mutex
	byID    map[int]*resolution
}

// NewReader returns a Reader for a reader schema (the generated Schema constant of a contract).
func NewReader[T any](readerSchema string, writers *Writers) (*Reader[T], error) {
	s, err := avro.ParseWithCache(readerSchema, "", &avro.SchemaCache{})
	if err != nil {
		return nil, fmt.Errorf("codec: reader schema: %w", err)
	}
	return &Reader[T]{reader: s, writers: writers, byID: map[int]*resolution{}}, nil
}

func (r *Reader[T]) resolve(ctx context.Context, id int) *resolution {
	r.mu.Lock()
	res, ok := r.byID[id]
	r.mu.Unlock()
	if ok {
		return res
	}
	res = &resolution{}
	w, err := r.writers.Get(ctx, id)
	if err != nil {
		// A registry outage is not a property of the record: do not cache it.
		return &resolution{err: &DecodeError{WriterID: id, Stage: "schema", Err: err}}
	}
	res.writer = w
	resolved, err := avro.NewSchemaCompatibility().Resolve(r.reader, w)
	if err != nil {
		res.err = &DecodeError{WriterID: id, Stage: "resolve", Err: err}
	} else {
		res.resolved = resolved
	}
	r.mu.Lock()
	r.byID[id] = res
	r.mu.Unlock()
	return res
}

// Decode decodes a wire-format value into T.
func (r *Reader[T]) Decode(ctx context.Context, value []byte) (T, Meta, error) {
	var out T
	id, body, err := Split(value)
	if err != nil {
		return out, Meta{}, err
	}
	meta := Meta{WriterID: id}
	res := r.resolve(ctx, id)
	if res.err != nil {
		return out, meta, res.err
	}
	if err := checkLength(res.writer, body); err != nil {
		return out, meta, &DecodeError{WriterID: id, Stage: "length", Err: err}
	}
	if err := avro.Unmarshal(res.resolved, body, &out); err != nil {
		return out, meta, &DecodeError{WriterID: id, Stage: "body", Err: err}
	}
	return out, meta, nil
}

// checkLength checks that the body is exactly one datum of the writer schema: not short,
// no bytes after it (the Avro library reads some short bodies without an error and ignores
// trailing bytes).
func checkLength(writer avro.Schema, body []byte) error {
	n, err := datumLength(writer, body)
	if err != nil {
		return fmt.Errorf("%w: %v", ErrUndecodable, err)
	}
	if n != len(body) {
		return fmt.Errorf("%w: %d bytes after the datum (body %d bytes, datum %d)", ErrUndecodable, len(body)-n, len(body), n)
	}
	return nil
}

// DecodeWithWriter decodes a value with its own writer schema into a generic value, for display
// only (streamctl inspect --decode). Consumers never use it.
func DecodeWithWriter(ctx context.Context, writers *Writers, value []byte) (any, int, error) {
	id, body, err := Split(value)
	if err != nil {
		return nil, 0, err
	}
	w, err := writers.Get(ctx, id)
	if err != nil {
		return nil, id, &DecodeError{WriterID: id, Stage: "schema", Err: err}
	}
	if err := checkLength(w, body); err != nil {
		return nil, id, &DecodeError{WriterID: id, Stage: "length", Err: err}
	}
	var generic any
	if err := avro.Unmarshal(w, body, &generic); err != nil {
		return nil, id, &DecodeError{WriterID: id, Stage: "body", Err: err}
	}
	return generic, id, nil
}

// Writer encodes values of one contract with a registered writer schema.
type Writer[T any] struct {
	id     int
	schema avro.Schema
}

// NewWriter returns a Writer for a schema registered under id.
func NewWriter[T any](id int, schema string) (*Writer[T], error) {
	s, err := avro.ParseWithCache(schema, "", &avro.SchemaCache{})
	if err != nil {
		return nil, err
	}
	return &Writer[T]{id: id, schema: s}, nil
}

// Encode returns the wire-format value of v.
func (w *Writer[T]) Encode(v T) ([]byte, error) {
	var buf bytes.Buffer
	if err := avro.NewEncoderForSchema(w.schema, &buf).Encode(v); err != nil {
		return nil, err
	}
	return Join(w.id, buf.Bytes()), nil
}

// EncodeGeneric encodes a generic value (maps, slices) with a writer schema text.
func EncodeGeneric(id int, schema string, v any) ([]byte, error) {
	s, err := avro.ParseWithCache(schema, "", &avro.SchemaCache{})
	if err != nil {
		return nil, err
	}
	body, err := avro.Marshal(s, v)
	if err != nil {
		return nil, err
	}
	return Join(id, body), nil
}

// IsDecodeError reports whether err is a property of the record (it will fail every time),
// as opposed to an outage of the registry.
func IsDecodeError(err error) bool {
	var de *DecodeError
	if !errors.As(err, &de) {
		return false
	}
	return de.Stage != "schema"
}
