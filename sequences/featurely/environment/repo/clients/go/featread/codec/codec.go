// Package codec is the Go port of the online store's value codec, featurely/online/codec.py
// (ADR 0003). The codec is part of the slot contract and does not change: a stored value is one tag
// byte, then the payload.
//
//	I  int64, 8 bytes big-endian           (dtype int; also the cutoff field, epoch ms)
//	F  float64, 8 bytes IEEE 754 big-endian (dtype float64)
//	M  money: int64 minor units, as I      (dtype money)
//	B  bool, one byte 0 or 1               (dtype bool)
//	S  UTF-8 string                        (dtype string)
//	N  explicit missing, no payload
//
// Streaming counters are plain integers (HINCRBY), not codec values: see ParseCounter.
package codec

import (
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"strconv"
)

// Tags of the codec.
const (
	TagInt     byte = 'I'
	TagFloat   byte = 'F'
	TagMoney   byte = 'M'
	TagBool    byte = 'B'
	TagString  byte = 'S'
	TagMissing byte = 'N'
)

var tags = map[string]byte{"int": TagInt, "float64": TagFloat, "money": TagMoney, "bool": TagBool, "string": TagString}

// TagFor is the tag of a dtype; ok is false for a dtype the codec does not know.
func TagFor(dtype string) (string, bool) {
	t, ok := tags[dtype]
	if !ok {
		return "", false
	}
	return string(t), true
}

// Value is a decoded value. Tag is TagMissing for a field that is absent or holds N.
type Value struct {
	Tag   byte
	Int   int64 // I and M
	Float float64
	Bool  bool
	Str   string
}

// Missing is the missing value.
var Missing = Value{Tag: TagMissing}

// IsMissing reports whether the value is missing.
func (v Value) IsMissing() bool { return v.Tag == TagMissing || v.Tag == 0 }

// Any is the value as a Go value: int64 (I, M), float64, bool, string, or nil when missing.
func (v Value) Any() any {
	switch v.Tag {
	case TagInt, TagMoney:
		return v.Int
	case TagFloat:
		return v.Float
	case TagBool:
		return v.Bool
	case TagString:
		return v.Str
	}
	return nil
}

// MarshalJSON writes the value as Python's json.dumps writes the decoded value: a missing value is
// null, a float keeps a fraction or exponent so that it reads back as a float.
func (v Value) MarshalJSON() ([]byte, error) {
	if v.Tag == TagFloat {
		return []byte(FormatFloat(v.Float)), nil
	}
	return json.Marshal(v.Any())
}

// String is the value for people: Python's repr of the decoded value (None, True, 4150.0).
func (v Value) String() string {
	switch v.Tag {
	case TagInt, TagMoney:
		return strconv.FormatInt(v.Int, 10)
	case TagFloat:
		return FormatFloat(v.Float)
	case TagBool:
		if v.Bool {
			return "True"
		}
		return "False"
	case TagString:
		return strconv.Quote(v.Str)
	}
	return "None"
}

// FormatFloat writes a float64 as Python's repr does for finite values (4150.0, 0.25, 1e+16).
func FormatFloat(f float64) string {
	switch {
	case math.IsNaN(f):
		return "NaN"
	case math.IsInf(f, 1):
		return "Infinity"
	case math.IsInf(f, -1):
		return "-Infinity"
	}
	abs := math.Abs(f)
	if abs != 0 && (abs < 1e-4 || abs >= 1e16) {
		s := strconv.FormatFloat(f, 'e', -1, 64)
		// Python writes the exponent with at least two digits: 1e-05, 1e+16.
		for i := len(s) - 1; i >= 0; i-- {
			if s[i] == '+' || s[i] == '-' {
				if len(s)-i-1 < 2 {
					s = s[:i+1] + "0" + s[i+1:]
				}
				break
			}
		}
		return s
	}
	s := strconv.FormatFloat(f, 'f', -1, 64)
	for i := 0; i < len(s); i++ {
		if s[i] == '.' {
			return s
		}
	}
	return s + ".0"
}

// ErrNotCodec is returned for bytes that are not a codec value.
var ErrNotCodec = errors.New("not a codec value")

// Decode is the value of a stored field. raw is nil for an absent field.
func Decode(raw []byte) (Value, error) {
	if raw == nil || (len(raw) == 1 && raw[0] == TagMissing) {
		return Missing, nil
	}
	if len(raw) == 0 {
		return Value{}, fmt.Errorf("%w: empty", ErrNotCodec)
	}
	tag, payload := raw[0], raw[1:]
	switch tag {
	case TagInt, TagMoney:
		if len(payload) != 8 {
			return Value{}, fmt.Errorf("%w: %c with %d payload bytes", ErrNotCodec, tag, len(payload))
		}
		return Value{Tag: tag, Int: int64(binary.BigEndian.Uint64(payload))}, nil
	case TagFloat:
		if len(payload) != 8 {
			return Value{}, fmt.Errorf("%w: F with %d payload bytes", ErrNotCodec, len(payload))
		}
		return Value{Tag: tag, Float: math.Float64frombits(binary.BigEndian.Uint64(payload))}, nil
	case TagBool:
		// codec.py reads exactly 0x01 as true and anything else as false.
		return Value{Tag: tag, Bool: len(payload) == 1 && payload[0] == 1}, nil
	case TagString:
		return Value{Tag: tag, Str: string(payload)}, nil
	}
	return Value{}, fmt.Errorf("%w: %q", ErrNotCodec, truncate(raw, 16))
}

func truncate(b []byte, n int) []byte {
	if len(b) > n {
		return b[:n]
	}
	return b
}

// Encode is a value of a dtype as stored; nil is the explicit missing value. Numbers may be any Go
// integer or float type, or a json.Number.
func Encode(value any, dtype string) ([]byte, error) {
	if value == nil {
		return []byte{TagMissing}, nil
	}
	tag, ok := tags[dtype]
	if !ok {
		return nil, fmt.Errorf("unknown dtype %q", dtype)
	}
	switch tag {
	case TagInt, TagMoney:
		n, err := asInt(value)
		if err != nil {
			return nil, err
		}
		return EncodeInt(tag, n), nil
	case TagFloat:
		f, err := asFloat(value)
		if err != nil {
			return nil, err
		}
		out := make([]byte, 9)
		out[0] = TagFloat
		binary.BigEndian.PutUint64(out[1:], math.Float64bits(f))
		return out, nil
	case TagBool:
		b, err := asBool(value)
		if err != nil {
			return nil, err
		}
		if b {
			return []byte{TagBool, 1}, nil
		}
		return []byte{TagBool, 0}, nil
	}
	s, ok := value.(string)
	if !ok {
		s = fmt.Sprint(value)
	}
	return append([]byte{TagString}, s...), nil
}

// EncodeInt is an int64 under tag I or M.
func EncodeInt(tag byte, n int64) []byte {
	out := make([]byte, 9)
	out[0] = tag
	binary.BigEndian.PutUint64(out[1:], uint64(n))
	return out
}

// Python's int() of a float truncates toward zero; so do these conversions.
func asInt(v any) (int64, error) {
	switch n := v.(type) {
	case int:
		return int64(n), nil
	case int32:
		return int64(n), nil
	case int64:
		return n, nil
	case uint32:
		return int64(n), nil
	case float64:
		return int64(n), nil
	case bool:
		if n {
			return 1, nil
		}
		return 0, nil
	case json.Number:
		if i, err := n.Int64(); err == nil {
			return i, nil
		}
		f, err := n.Float64()
		if err != nil {
			return 0, err
		}
		return int64(f), nil
	case string:
		return strconv.ParseInt(n, 10, 64)
	}
	return 0, fmt.Errorf("not an integer: %T", v)
}

func asFloat(v any) (float64, error) {
	switch n := v.(type) {
	case float64:
		return n, nil
	case float32:
		return float64(n), nil
	case int:
		return float64(n), nil
	case int64:
		return float64(n), nil
	case json.Number:
		return n.Float64()
	case string:
		return strconv.ParseFloat(n, 64)
	}
	return 0, fmt.Errorf("not a number: %T", v)
}

func asBool(v any) (bool, error) {
	switch b := v.(type) {
	case bool:
		return b, nil
	case int:
		return b != 0, nil
	case int64:
		return b != 0, nil
	case float64:
		return b != 0, nil
	case json.Number:
		f, err := b.Float64()
		return f != 0, err
	case string:
		return b != "", nil
	}
	return false, fmt.Errorf("not a bool: %T", v)
}

// ParseCounter is a streaming counter as stored by HINCRBY: a plain decimal integer.
func ParseCounter(raw []byte) (int64, error) {
	return strconv.ParseInt(string(raw), 10, 64)
}
