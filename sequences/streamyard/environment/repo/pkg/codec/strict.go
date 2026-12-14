package codec

import (
	"encoding/binary"
	"errors"
	"fmt"

	"github.com/hamba/avro/v2"
)

// errShort is a body that ends inside a datum.
var errShort = errors.New("unexpected end of the datum")

// datumLength walks one datum of a schema over b and returns how many bytes it takes. It reads
// the encoding as the Avro specification defines it (including arrays and maps written in blocks
// with byte sizes), independently of the decoder, so a body that is short or has bytes after its
// datum is told apart from a good one whatever encoder wrote it.
func datumLength(s avro.Schema, b []byte) (int, error) {
	w := &walker{b: b}
	if err := w.walk(s, 0); err != nil {
		return w.pos, err
	}
	return w.pos, nil
}

type walker struct {
	b   []byte
	pos int
}

func (w *walker) need(n int) error {
	if n < 0 || w.pos+n > len(w.b) {
		return errShort
	}
	return nil
}

func (w *walker) varint() (int64, error) {
	v, n := binary.Varint(w.b[w.pos:])
	if n <= 0 {
		return 0, errShort
	}
	w.pos += n
	return v, nil
}

func (w *walker) skip(n int64) error {
	if n < 0 || n > int64(len(w.b)) {
		return errShort
	}
	if err := w.need(int(n)); err != nil {
		return err
	}
	w.pos += int(n)
	return nil
}

func (w *walker) walk(s avro.Schema, depth int) error {
	if depth > 64 {
		return fmt.Errorf("schema nested too deep")
	}
	switch t := s.(type) {
	case *avro.RefSchema:
		return w.walk(t.Schema(), depth+1)
	case *avro.RecordSchema:
		for _, f := range t.Fields() {
			if err := w.walk(f.Type(), depth+1); err != nil {
				return err
			}
		}
		return nil
	case *avro.EnumSchema:
		i, err := w.varint()
		if err != nil {
			return err
		}
		if i < 0 || int(i) >= len(t.Symbols()) {
			return fmt.Errorf("enum %s: index %d out of range", t.Name(), i)
		}
		return nil
	case *avro.UnionSchema:
		i, err := w.varint()
		if err != nil {
			return err
		}
		types := t.Types()
		if i < 0 || int(i) >= len(types) {
			return fmt.Errorf("union index %d out of range", i)
		}
		return w.walk(types[i], depth+1)
	case *avro.ArraySchema:
		return w.blocks(func() error { return w.walk(t.Items(), depth+1) })
	case *avro.MapSchema:
		return w.blocks(func() error {
			if err := w.str(); err != nil {
				return err
			}
			return w.walk(t.Values(), depth+1)
		})
	case *avro.FixedSchema:
		return w.skip(int64(t.Size()))
	}
	switch s.Type() {
	case avro.Null:
		return nil
	case avro.Boolean:
		return w.skip(1)
	case avro.Int, avro.Long:
		_, err := w.varint()
		return err
	case avro.Float:
		return w.skip(4)
	case avro.Double:
		return w.skip(8)
	case avro.String, avro.Bytes:
		return w.str()
	}
	return fmt.Errorf("unsupported schema type %s", s.Type())
}

func (w *walker) str() error {
	n, err := w.varint()
	if err != nil {
		return err
	}
	return w.skip(n)
}

// blocks walks the blocks of an array or a map: a count, then that many items; a negative count is
// followed by the block's size in bytes; a zero count ends.
func (w *walker) blocks(item func() error) error {
	for {
		n, err := w.varint()
		if err != nil {
			return err
		}
		if n == 0 {
			return nil
		}
		if n < 0 {
			n = -n
			if _, err := w.varint(); err != nil {
				return err
			}
		}
		for i := int64(0); i < n; i++ {
			if err := item(); err != nil {
				return err
			}
		}
	}
}
