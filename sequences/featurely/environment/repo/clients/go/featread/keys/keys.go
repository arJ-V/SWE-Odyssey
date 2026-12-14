// Package keys is the Go port of the store's key encoder, featurely/online/keys.py (ADR 0003).
//
// Every Redis key and hash field the store uses is built by keys.py; this package builds and reads
// the same ones, byte for byte, for services that read the online store without the Python SDK
// (ADR 0013). It is not a second definition of the layout: keys.py is the layout, and `featctl
// validate` (H3-vectors) checks this port against registry/key_vectors.yaml and against keys.py
// itself for every online version and probe id. A change to keys.py that changes a key, a field or
// what decode_key reads changes this file in the same commit.
//
//	fl:<view>:<entity_id>       hash   <feature> -> codec value; _ts -> codec I, the cutoff (epoch ms)
//	                                   of the run that last wrote this hash
//	fl:st:<view>:<entity_id>    hash   <feature>|<yyyymmdd>|<input> -> plain integer (HINCRBY)
//	fl:_sys:cursor:<source>     string manifest lines the streaming consumer has gone past
//	fl:_sys:applied:<source>    set    batch ids the streaming consumer has applied
//	fl:_sys:built:<ref>         string the hash and slot a streaming version's counters were last built with
//	fl:_sys:key_format          string KEY_FORMAT of the keys in the store
//
// One hash per entity and view. Entity ids are opaque strings, used as they are, never escaped;
// DecodeKey takes everything after the view as the id.
package keys

import (
	"strings"
)

// KeyFormat is keys.py's KEY_FORMAT: the layout this package builds. A store whose
// fl:_sys:key_format differs holds keys of another layout, which this package must not read.
const KeyFormat = 1

const (
	Prefix         = "fl"
	Streaming      = "st"
	System         = "_sys"
	FieldSeparator = "|"
	cutoffField    = "_ts"
)

// Kind is what a key of the store holds.
type Kind string

const (
	KindValues   Kind = "values"   // a view's hash of an entity: values and their cutoff
	KindCounters Kind = "counters" // streaming counters of an entity in a view
	KindSystem   Kind = "system"   // the store's own bookkeeping (fl:_sys:...)
)

// Decoded is what DecodeKey reads from a key: keys.py's DecodedKey. View, Entity and Version are
// empty (zero) for a system key, whose name parts are in Parts.
type Decoded struct {
	Kind    Kind
	View    string
	Entity  string
	Version int
	Parts   []string
}

// OnlineKey is the hash holding an entity's values in a view. The version is accepted and, in this
// key format, not part of the key: it is reserved for versioned views (keys.py, online_key).
func OnlineKey(view, entity string, version int) string {
	return Prefix + ":" + view + ":" + entity
}

// BucketKey is the hash holding an entity's streaming counters in a view (keys.py, bucket_key).
func BucketKey(view, entity string, version int) string {
	return Prefix + ":" + Streaming + ":" + view + ":" + entity
}

// StateKey is a key of the store's own bookkeeping: StateKey("cursor", "orders") is
// fl:_sys:cursor:orders.
func StateKey(name string, parts ...string) string {
	return strings.Join(append([]string{Prefix, System, name}, parts...), ":")
}

// ValueField is the field of a feature's value in its view's hash.
func ValueField(feature string) string {
	return feature
}

// CutoffField is the field holding the cutoff of the run a value came from: one per hash.
func CutoffField(feature string) string {
	return cutoffField
}

// CounterField is the field of one input's counter of a streaming feature on one UTC day (yyyymmdd).
func CounterField(feature, day, input string) string {
	return strings.Join([]string{feature, day, input}, FieldSeparator)
}

// ParseCounterField reads (feature, yyyymmdd, input) from a counter field; ok is false for any
// other field.
func ParseCounterField(field string) (feature, day, input string, ok bool) {
	parts := strings.Split(field, FieldSeparator)
	if len(parts) != 3 {
		return "", "", "", false
	}
	return parts[0], parts[1], parts[2], true
}

// DecodeKey reads what a key of the store is; ok is false for a key that is not one of the store's.
// It follows keys.py's decode_key line for line, including what it does with ids that hold ":".
func DecodeKey(key string) (Decoded, bool) {
	parts := strings.Split(key, ":")
	if len(parts) < 2 || parts[0] != Prefix {
		return Decoded{}, false
	}
	if parts[1] == System {
		return Decoded{Kind: KindSystem, Parts: append([]string(nil), parts[2:]...)}, true
	}
	if parts[1] == Streaming {
		if len(parts) < 4 {
			return Decoded{}, false
		}
		return Decoded{Kind: KindCounters, View: parts[2], Entity: strings.Join(parts[3:], ":"), Version: 1}, true
	}
	if len(parts) < 3 {
		return Decoded{}, false
	}
	return Decoded{Kind: KindValues, View: parts[1], Entity: strings.Join(parts[2:], ":"), Version: 1}, true
}

// ViewPatterns are the SCAN MATCH patterns of every key of a view (values and counters).
func ViewPatterns(view string) []string {
	return []string{Prefix + ":" + view + ":*", Prefix + ":" + Streaming + ":" + view + ":*"}
}

// StorePattern is the SCAN MATCH pattern of every key of the store.
func StorePattern() string {
	return Prefix + ":*"
}

// Build is the key the encoder builds for a decoded values or counters key: OnlineKey or BucketKey
// of its view, entity and version. A key belongs to an entity when DecodeKey reads the entity from
// it and Build gives that very key back (ADR 0012, as erasure decides it).
func Build(d Decoded) (string, bool) {
	switch d.Kind {
	case KindValues:
		return OnlineKey(d.View, d.Entity, versionOr1(d.Version)), true
	case KindCounters:
		return BucketKey(d.View, d.Entity, versionOr1(d.Version)), true
	}
	return "", false
}

func versionOr1(v int) int {
	if v == 0 {
		return 1
	}
	return v
}

// globSpecial are the characters SCAN MATCH reads as pattern syntax.
const globSpecial = "\\*?[]"

// GlobEscape is text as a literal inside a Redis glob pattern: a backslash before each of \ * ? [ ].
// Entity ids are opaque and may hold any of them (ADR 0003).
func GlobEscape(text string) string {
	var b strings.Builder
	for i := 0; i < len(text); i++ { // bytes, not runes: an id need not be valid UTF-8
		if strings.IndexByte(globSpecial, text[i]) >= 0 {
			b.WriteByte('\\')
		}
		b.WriteByte(text[i])
	}
	return b.String()
}

// EntityPatterns are SCAN MATCH patterns that find every key of view holding entity (and maybe
// more: an owner's id is a prefix of its members' ids). Callers keep a key only when it belongs to
// the entity (Build).
func EntityPatterns(view, entity string) []string {
	var out []string
	for _, p := range ViewPatterns(view) {
		if strings.HasSuffix(p, "*") {
			out = append(out, p+GlobEscape(entity)+"*")
		} else {
			out = append(out, p)
		}
	}
	return out
}
