package protolint

import (
	"encoding/json"
	"fmt"
	"os"
	"sort"
	"strconv"
)

// LockFile is api/proto.lock: the API as last released.
type LockFile struct {
	Messages map[string]LockMessage `json:"messages"`
	Enums    map[string]LockEnum    `json:"enums"`
	Services map[string]LockService `json:"services"`
}

// LockMessage is a message in the lock; fields by number.
type LockMessage struct {
	File            string               `json:"file"`
	Fields          map[string]LockField `json:"fields"`
	ReservedNumbers []int32              `json:"reserved_numbers"`
	ReservedNames   []string             `json:"reserved_names"`
}

// LockField is a field in the lock.
type LockField struct {
	Name  string `json:"name"`
	Type  string `json:"type"`
	Label string `json:"label"`
}

// LockEnum is an enum in the lock; values by number.
type LockEnum struct {
	File            string            `json:"file"`
	Values          map[string]string `json:"values"`
	ReservedNumbers []int32           `json:"reserved_numbers"`
	ReservedNames   []string          `json:"reserved_names"`
}

// LockService is a service in the lock.
type LockService struct {
	File string            `json:"file"`
	RPCs map[string]Method `json:"rpcs"`
}

// Finding is one incompatibility: where (api/<file>#<name>) and what.
type Finding struct{ Where, What string }

// LockOf records an API.
func LockOf(api *API) *LockFile {
	l := &LockFile{Messages: map[string]LockMessage{}, Enums: map[string]LockEnum{}, Services: map[string]LockService{}}
	for name, m := range api.Messages {
		lm := LockMessage{File: m.File, Fields: map[string]LockField{}, ReservedNumbers: sorted32(m.ReservedNumbers),
			ReservedNames: sortedStrings(m.ReservedNames)}
		for n, f := range m.Fields {
			lm.Fields[strconv.Itoa(int(n))] = LockField{Name: f.Name, Type: f.Type, Label: f.Label}
		}
		l.Messages[name] = lm
	}
	for name, e := range api.Enums {
		le := LockEnum{File: e.File, Values: map[string]string{}, ReservedNumbers: sorted32(e.ReservedNumbers),
			ReservedNames: sortedStrings(e.ReservedNames)}
		for n, v := range e.Values {
			le.Values[strconv.Itoa(int(n))] = v
		}
		l.Enums[name] = le
	}
	for name, s := range api.Services {
		l.Services[name] = LockService{File: s.File, RPCs: s.Methods}
	}
	return l
}

func sorted32(in []int32) []int32 {
	out := append([]int32{}, in...)
	sort.Slice(out, func(i, j int) bool { return out[i] < out[j] })
	return out
}

func sortedStrings(in []string) []string {
	out := append([]string{}, in...)
	sort.Strings(out)
	return out
}

// ReadLock reads a lock file.
func ReadLock(path string) (*LockFile, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var l LockFile
	if err := json.Unmarshal(raw, &l); err != nil {
		return nil, fmt.Errorf("%s: %w", path, err)
	}
	return &l, nil
}

// WriteLock writes a lock file.
func WriteLock(path string, l *LockFile) error {
	raw, err := json.MarshalIndent(l, "", "  ")
	if err != nil {
		return err
	}
	return os.WriteFile(path, append(raw, '\n'), 0o644)
}

func where(file, name string) string { return "api/" + file + "#" + ShortName(name) }

func has32(list []int32, n int32) bool {
	for _, x := range list {
		if x == n {
			return true
		}
	}
	return false
}

func hasString(list []string, s string) bool {
	for _, x := range list {
		if x == s {
			return true
		}
	}
	return false
}

func removed(kind string, number int32, name string, reservedNumber, reservedName bool) string {
	missing := ""
	switch {
	case !reservedNumber && !reservedName:
		missing = "number and name not reserved"
	case !reservedNumber:
		missing = "number not reserved"
	case !reservedName:
		missing = "name not reserved"
	default:
		return ""
	}
	return fmt.Sprintf("%s %d %q removed; %s", kind, number, name, missing)
}

// Compare lists what the API changed incompatibly since the lock.
func Compare(lock *LockFile, api *API) []Finding {
	var out []Finding
	for _, name := range sortedKeysOf(lock.Messages) {
		lm := lock.Messages[name]
		m, ok := api.Messages[name]
		if !ok {
			out = append(out, Finding{where(lm.File, name), "message removed"})
			continue
		}
		for _, key := range sortedKeysOf(lm.Fields) {
			lf := lm.Fields[key]
			n64, _ := strconv.Atoi(key)
			n := int32(n64)
			f, ok := m.Fields[n]
			if !ok {
				if what := removed("field", n, lf.Name, has32(m.ReservedNumbers, n), hasString(m.ReservedNames, lf.Name)); what != "" {
					out = append(out, Finding{where(m.File, name), what})
				}
				continue
			}
			if f.Name != lf.Name || f.Type != lf.Type || f.Label != lf.Label {
				out = append(out, Finding{where(m.File, name), fmt.Sprintf("field %d %q changed: was %s %s %s, is %s %s %s",
					n, lf.Name, lf.Label, lf.Type, lf.Name, f.Label, f.Type, f.Name)})
			}
		}
		out = append(out, unreserved(where(m.File, name), "field", lm.ReservedNumbers, lm.ReservedNames, m.ReservedNumbers,
			m.ReservedNames, func(n int32) (string, bool) { f, ok := m.Fields[n]; return f.Name, ok })...)
	}
	for _, name := range sortedKeysOf(lock.Enums) {
		le := lock.Enums[name]
		e, ok := api.Enums[name]
		if !ok {
			out = append(out, Finding{where(le.File, name), "enum removed"})
			continue
		}
		for _, key := range sortedKeysOf(le.Values) {
			n64, _ := strconv.Atoi(key)
			n := int32(n64)
			v, ok := e.Values[n]
			if !ok {
				if what := removed("value", n, le.Values[key], has32(e.ReservedNumbers, n), hasString(e.ReservedNames, le.Values[key])); what != "" {
					out = append(out, Finding{where(e.File, name), what})
				}
				continue
			}
			if v != le.Values[key] {
				out = append(out, Finding{where(e.File, name), fmt.Sprintf("value %d renamed from %s to %s", n, le.Values[key], v)})
			}
		}
		out = append(out, unreserved(where(e.File, name), "value", le.ReservedNumbers, le.ReservedNames, e.ReservedNumbers,
			e.ReservedNames, func(n int32) (string, bool) { v, ok := e.Values[n]; return v, ok })...)
	}
	for _, name := range sortedKeysOf(lock.Services) {
		ls := lock.Services[name]
		s, ok := api.Services[name]
		if !ok {
			out = append(out, Finding{where(ls.File, name), "service removed"})
			continue
		}
		for _, rpc := range sortedKeysOf(ls.RPCs) {
			m, ok := s.Methods[rpc]
			switch {
			case !ok:
				out = append(out, Finding{where(s.File, name+"."+rpc), "rpc removed"})
			case m != ls.RPCs[rpc]:
				out = append(out, Finding{where(s.File, name+"."+rpc), "rpc changed its request or response type"})
			}
		}
	}
	return out
}

func sortedKeysOf[V any](m map[string]V) []string {
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	sort.Slice(keys, func(i, j int) bool {
		a, errA := strconv.Atoi(keys[i])
		b, errB := strconv.Atoi(keys[j])
		if errA == nil && errB == nil {
			return a < b
		}
		return keys[i] < keys[j]
	})
	return keys
}

// unreserved lists the reservations of the lock that the API no longer has: a reserved number or
// name stays reserved for good, or an old client would read a new field as the removed one.
func unreserved(at, kind string, lockNumbers []int32, lockNames []string, numbers []int32, names []string,
	use func(int32) (string, bool)) []Finding {
	var out []Finding
	for _, n := range lockNumbers {
		if has32(numbers, n) {
			continue
		}
		if name, used := use(n); used {
			out = append(out, Finding{at, fmt.Sprintf("%s %d %q reuses a reserved number", kind, n, name)})
		} else {
			out = append(out, Finding{at, fmt.Sprintf("number %d was reserved; it is no longer reserved", n)})
		}
	}
	for _, s := range lockNames {
		if !hasString(names, s) {
			out = append(out, Finding{at, fmt.Sprintf("name %q was reserved; it is no longer reserved", s)})
		}
	}
	return out
}
