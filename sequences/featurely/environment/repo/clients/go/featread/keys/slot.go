package keys

import (
	"encoding/json"
	"fmt"
	"sort"
	"strings"
)

// Placeholders of a slot's templates (ADR 0001): the id as it appears in keys, the UTC day
// (yyyymmdd) and a streaming version's input.
const (
	EntityHole = "{entity}"
	DayHole    = "{day}"
	InputHole  = "{input}"
)

// Template is one part of a slot: a key and a field, both templates over the placeholders. It is a
// JSON array of two strings, as registry/registry.lock and key_vectors.yaml write it.
type Template [2]string

// Key is the template's key.
func (t Template) Key() string { return t[0] }

// Field is the template's field.
func (t Template) Field() string { return t[1] }

// Fill is the template with its placeholders bound, as the graders and featctl bind them: plain
// substitution of each placeholder, the entity as it appears in keys.
func (t Template) Fill(entity, day, input string) (key, field string) {
	r := strings.NewReplacer(EntityHole, entity, DayHole, day, InputHole, input)
	return r.Replace(t[0]), r.Replace(t[1])
}

// Slot is where a version lives in the online store, by part:
//
//	batch      "value" and "cutoff"
//	streaming  "counters"
type Slot map[string]Template

// Parts of a slot.
const (
	PartValue    = "value"
	PartCutoff   = "cutoff"
	PartCounters = "counters"
)

// Equal reports whether two slots have the same parts with the same templates.
func (s Slot) Equal(o Slot) bool {
	if len(s) != len(o) {
		return false
	}
	for part, t := range s {
		if u, ok := o[part]; !ok || u != t {
			return false
		}
	}
	return true
}

// String is the slot as `part key field` lines in part order, for messages.
func (s Slot) String() string {
	parts := make([]string, 0, len(s))
	for part := range s {
		parts = append(parts, part)
	}
	sort.Strings(parts)
	var b strings.Builder
	for i, part := range parts {
		if i > 0 {
			b.WriteString("; ")
		}
		fmt.Fprintf(&b, "%s %s %s", part, s[part][0], s[part][1])
	}
	return b.String()
}

// MarshalJSON writes parts in sorted order, as Python's json.dumps(sort_keys=True) does.
func (s Slot) MarshalJSON() ([]byte, error) {
	m := map[string][2]string{}
	for part, t := range s {
		m[part] = t
	}
	return json.Marshal(m)
}

// SlotRequest is what the encoder needs to place a version: its registry entry's name, version,
// view, mode and online flag (featctl's slot request; inputs are carried, not used).
type SlotRequest struct {
	Name    string   `json:"name"`
	Version int      `json:"version"`
	View    string   `json:"view"`
	Mode    string   `json:"mode"`
	Online  bool     `json:"online"`
	Inputs  []string `json:"inputs,omitempty"`
}

// SlotOf is keys.py's slot(): the version's slot built by calling the key and field builders with
// the placeholders. ok is false for a version that is not served online (it has no slot).
func SlotOf(req SlotRequest) (Slot, bool) {
	if !req.Online {
		return nil, false
	}
	if req.Mode == "streaming" {
		return Slot{PartCounters: {BucketKey(req.View, EntityHole, req.Version), CounterField(req.Name, DayHole, InputHole)}}, true
	}
	key := OnlineKey(req.View, EntityHole, req.Version)
	return Slot{
		PartValue:  {key, ValueField(req.Name)},
		PartCutoff: {key, CutoffField(req.Name)},
	}, true
}
