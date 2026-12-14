// Package vectors answers the gate's H3-vectors request with this port's encoder and codec, in the
// shape the store's own child process answers it (featctl's tool:probe), so the gate compares the
// three implementations with one piece of code (ADR 0013, "Keeping the three in step").
//
// The request, JSON on stdin of cmd/featread-vectors:
//
//	{"vectors":   {"online_key": [...], "bucket_key": [...], "decode_key": [...], "slot": [...], "codec": [...]},
//	 "slots":     {"<ref>": <slot request>, ...},        every version in the registry
//	 "keys":      {"<ref>": {"view", "version", "mode"}}, every online version
//	 "probe_ids": ["c_000001", ...],
//	 "decode":    ["fl:...", ...]}                       keys to decode (those keys.py built)
//
// The answer: key_format, and for each part of the request a list or map of outputs in the same
// order; an output that failed is {"error": "..."}.
package vectors

import (
	"bytes"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"

	"featurely/clients/go/featread/codec"
	"featurely/clients/go/featread/keys"
)

// Request is the gate's request.
type Request struct {
	Vectors  map[string][]map[string]any  `json:"vectors"`
	Slots    map[string]*keys.SlotRequest `json:"slots"`
	Keys     map[string]KeyRequest        `json:"keys"`
	ProbeIDs []string                     `json:"probe_ids"`
	Decode   []string                     `json:"decode"`
}

// KeyRequest is how to build a version's key for a probe id.
type KeyRequest struct {
	View    string `json:"view"`
	Version int    `json:"version"`
	Mode    string `json:"mode"`
}

// Answer is what the gate compares.
type Answer struct {
	Reader    string                       `json:"reader"`
	KeyFormat int                          `json:"key_format"`
	Vectors   map[string][]any             `json:"vectors"`
	Slots     map[string]any               `json:"slots"`
	Keys      map[string]map[string]string `json:"keys"`
	Decode    []any                        `json:"decode"`
}

type failure struct {
	Error string `json:"error"`
}

// guard runs one computation; a panic or error becomes {"error": ...}, as the Python side's _guard.
func guard(compute func() (any, error)) (out any) {
	defer func() {
		if r := recover(); r != nil {
			out = failure{fmt.Sprintf("panic: %v", r)}
		}
	}()
	v, err := compute()
	if err != nil {
		return failure{err.Error()}
	}
	return v
}

// Decoded is decode_key's output: nulls for what a system key has not.
type Decoded struct {
	Kind    string  `json:"kind"`
	View    *string `json:"view"`
	Entity  *string `json:"entity"`
	Version *int    `json:"version"`
}

// DecodeOutput is DecodeKey's reading of key, as keys.py's decode_key reports it; nil when it is not
// one of the store's keys.
func DecodeOutput(key string) any {
	d, ok := keys.DecodeKey(key)
	if !ok {
		return nil
	}
	out := Decoded{Kind: string(d.Kind)}
	if d.Kind != keys.KindSystem {
		view, entity, version := d.View, d.Entity, d.Version
		out.View, out.Entity, out.Version = &view, &entity, &version
	}
	return out
}

func str(m map[string]any, k string) (string, error) {
	s, ok := m[k].(string)
	if !ok {
		return "", fmt.Errorf("vector field %q is not a string", k)
	}
	return s, nil
}

func number(m map[string]any, k string, def int) (int, error) {
	raw, ok := m[k]
	if !ok || raw == nil {
		return def, nil
	}
	switch n := raw.(type) {
	case json.Number:
		i, err := n.Int64()
		return int(i), err
	case string:
		var i int
		_, err := fmt.Sscanf(n, "%d", &i)
		return i, err
	}
	return 0, fmt.Errorf("vector field %q is not a number", k)
}

func vector(kind string, v map[string]any, slots map[string]*keys.SlotRequest) (any, error) {
	switch kind {
	case "online_key", "bucket_key":
		view, err := str(v, "view")
		if err != nil {
			return nil, err
		}
		entity := fmt.Sprint(v["entity"])
		version, err := number(v, "version", 1)
		if err != nil {
			return nil, err
		}
		if kind == "online_key" {
			return keys.OnlineKey(view, entity, version), nil
		}
		return keys.BucketKey(view, entity, version), nil
	case "decode_key":
		key, err := str(v, "key")
		if err != nil {
			return nil, err
		}
		return DecodeOutput(key), nil
	case "slot":
		ref, _ := v["ref"].(string)
		req := slots[ref]
		if req == nil {
			return nil, nil
		}
		if slot, ok := keys.SlotOf(*req); ok {
			return slot, nil
		}
		return nil, nil
	case "codec":
		dtype, err := str(v, "dtype")
		if err != nil {
			return nil, err
		}
		encoded, err := codec.Encode(v["value"], dtype)
		if err != nil {
			return nil, err
		}
		text, err := str(v, "hex")
		if err != nil {
			return nil, err
		}
		raw, err := hex.DecodeString(text)
		if err != nil {
			return nil, err
		}
		decoded, err := codec.Decode(raw)
		if err != nil {
			return nil, err
		}
		return map[string]any{"hex": hex.EncodeToString(encoded), "decoded": decoded}, nil
	}
	return nil, fmt.Errorf("unknown vector kind %q", kind)
}

// Compute is the answer to a request.
func Compute(req Request) Answer {
	out := Answer{Reader: "go", KeyFormat: keys.KeyFormat, Vectors: map[string][]any{}, Slots: map[string]any{},
		Keys: map[string]map[string]string{}, Decode: []any{}}
	for kind, list := range req.Vectors {
		answers := make([]any, len(list))
		for i, v := range list {
			kind, v := kind, v
			answers[i] = guard(func() (any, error) { return vector(kind, v, req.Slots) })
		}
		out.Vectors[kind] = answers
	}
	for ref, sr := range req.Slots {
		sr := sr
		out.Slots[ref] = guard(func() (any, error) {
			if sr == nil {
				return nil, nil
			}
			if slot, ok := keys.SlotOf(*sr); ok {
				return slot, nil
			}
			return nil, nil
		})
	}
	for ref, kr := range req.Keys {
		built := map[string]string{}
		for _, id := range req.ProbeIDs {
			if kr.Mode == "streaming" {
				built[id] = keys.BucketKey(kr.View, id, kr.Version)
			} else {
				built[id] = keys.OnlineKey(kr.View, id, kr.Version)
			}
		}
		out.Keys[ref] = built
	}
	for _, key := range req.Decode {
		key := key
		out.Decode = append(out.Decode, guard(func() (any, error) { return DecodeOutput(key), nil }))
	}
	return out
}

// Run reads a request and writes its answer.
func Run(in io.Reader, out io.Writer) error {
	data, err := io.ReadAll(in)
	if err != nil {
		return err
	}
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.UseNumber()
	var req Request
	if err := dec.Decode(&req); err != nil {
		return fmt.Errorf("the request is not valid: %w", err)
	}
	enc := json.NewEncoder(out)
	enc.SetEscapeHTML(false)
	return enc.Encode(Compute(req))
}
