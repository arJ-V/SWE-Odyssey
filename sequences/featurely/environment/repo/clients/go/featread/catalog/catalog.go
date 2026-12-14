// Package catalog reads what a direct reader needs to know about the feature versions it reads: each
// version's registry entry and its lock record (ADR 0001), as `bin/featctl registry show REF --json`
// prints them (ADR 0013, "What a service ships").
//
// A service does not read this repository's registry at run time. Its build runs `registry show
// --json` for every ref the service declares in registry/consumers.yaml, against the release it
// pins, and ships those documents with the binary; Load reads them back. registry/registry.lock can
// also be read on its own (ReadLock), for tools that only need slots.
package catalog

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"

	"featurely/clients/go/featread/keys"
)

// Doc is one document of `featctl registry show REF --json`.
type Doc struct {
	Ref              string      `json:"ref"`
	File             string      `json:"file"`
	Feature          FeatureInfo `json:"feature"`
	Version          VersionSpec `json:"version"`
	DefinitionSHA256 string      `json:"definition_sha256"`
	Lock             *LockEntry  `json:"lock"`
}

// FeatureInfo is a feature's registry file without its versions.
type FeatureInfo struct {
	Entity      string `json:"entity"`
	View        string `json:"view"`
	Owner       string `json:"owner"`
	Description string `json:"description"`
}

// VersionSpec is a version's registry entry (docs/registry.md).
type VersionSpec struct {
	Status    string          `json:"status"`
	Dtype     string          `json:"dtype"`
	Mode      string          `json:"mode"`
	Window    string          `json:"window"`
	Online    bool            `json:"online"`
	TTL       string          `json:"ttl"`
	Lag       string          `json:"lag"`
	Policy    string          `json:"missing_value_policy"`
	FillValue json.RawMessage `json:"fill_value,omitempty"`
	SQL       string          `json:"sql"`
	Stream    *StreamSpec     `json:"stream,omitempty"`
}

// StreamSpec is a streaming version's inputs and how they are aggregated over its window (ADR 0007).
type StreamSpec struct {
	Inputs      []string `json:"inputs"`
	Aggregation string   `json:"aggregation"`
}

// LockEntry is a version's entry in registry/registry.lock: the published record and its
// amendments, the latest of which is authoritative (ADR 0001).
type LockEntry struct {
	SHA256      string      `json:"sha256"`
	Slot        keys.Slot   `json:"slot"`
	PublishedAt string      `json:"published_at"`
	Amendments  []Amendment `json:"amendments"`
}

// Amendment is a change that kept a published version's meaning: a new hash, maybe a new slot.
type Amendment struct {
	SHA256 string    `json:"sha256"`
	Slot   keys.Slot `json:"slot"`
	Reason string    `json:"reason"`
	At     string    `json:"at"`
}

// Latest is the entry's authoritative record: its last amendment, or the published record.
func (e LockEntry) Latest() (sha string, slot keys.Slot) {
	if n := len(e.Amendments); n > 0 {
		return e.Amendments[n-1].SHA256, e.Amendments[n-1].Slot
	}
	return e.SHA256, e.Slot
}

// Version is what a reader uses of one feature version.
type Version struct {
	Ref         string
	Name        string
	Number      int
	Entity      string
	View        string
	Owner       string
	Status      string
	Mode        string // batch or streaming
	Dtype       string
	Window      string
	TTL         string
	Policy      string // missing_value_policy (ADR 0004); the reader reports it, never applies it
	Online      bool
	Inputs      []string
	Aggregation string
	Locked      bool      // published: the lock has an entry
	Slot        keys.Slot // the latest lock record's slot; nil when not served online
	SHA256      string    // the latest lock record's definition hash
	Amendments  int
}

// SlotRequest is what keys.SlotOf needs to place the version.
func (v *Version) SlotRequest() keys.SlotRequest {
	return keys.SlotRequest{Name: v.Name, Version: v.Number, View: v.View, Mode: v.Mode, Online: v.Online, Inputs: v.Inputs}
}

// Served reports whether the version is published and served online.
func (v *Version) Served() bool {
	return v.Locked && v.Online && v.Slot != nil
}

// ErrWindow is returned for a window that is not a whole number of days.
var ErrWindow = errors.New("not a window of days")

// WindowDays is a streaming window in whole UTC days: "1d" is today, "7d" today and the six days
// before it (docs/runbooks/streaming.md).
func (v *Version) WindowDays() (int, error) {
	w := strings.TrimSpace(v.Window)
	if !strings.HasSuffix(w, "d") {
		return 0, fmt.Errorf("%s: window %q: %w", v.Ref, v.Window, ErrWindow)
	}
	n, err := strconv.Atoi(strings.TrimSuffix(w, "d"))
	if err != nil || n < 1 {
		return 0, fmt.Errorf("%s: window %q: %w", v.Ref, v.Window, ErrWindow)
	}
	return n, nil
}

// ParseRef splits a pinned ref, <name>@<k>.
func ParseRef(ref string) (name string, version int, err error) {
	at := strings.LastIndexByte(ref, '@')
	if at <= 0 || at == len(ref)-1 {
		return "", 0, fmt.Errorf("%q is not a pinned ref <name>@<k>", ref)
	}
	k, err := strconv.Atoi(ref[at+1:])
	if err != nil || k < 1 {
		return "", 0, fmt.Errorf("%q is not a pinned ref <name>@<k>", ref)
	}
	return ref[:at], k, nil
}

// FromDoc is the version a document describes.
func FromDoc(d Doc) (*Version, error) {
	name, k, err := ParseRef(d.Ref)
	if err != nil {
		return nil, err
	}
	if d.Feature.View == "" {
		return nil, fmt.Errorf("%s: no view", d.Ref)
	}
	if d.Version.Mode != "batch" && d.Version.Mode != "streaming" {
		return nil, fmt.Errorf("%s: mode %q", d.Ref, d.Version.Mode)
	}
	v := &Version{
		Ref: d.Ref, Name: name, Number: k,
		Entity: d.Feature.Entity, View: d.Feature.View, Owner: d.Feature.Owner,
		Status: d.Version.Status, Mode: d.Version.Mode, Dtype: d.Version.Dtype, Window: d.Version.Window,
		TTL: d.Version.TTL, Policy: d.Version.Policy, Online: d.Version.Online,
	}
	if d.Version.Stream != nil {
		v.Inputs = append([]string(nil), d.Version.Stream.Inputs...)
		v.Aggregation = d.Version.Stream.Aggregation
	}
	if v.Mode == "streaming" && len(v.Inputs) == 0 {
		return nil, fmt.Errorf("%s: a streaming version without inputs", d.Ref)
	}
	if d.Lock != nil {
		v.Locked = true
		v.SHA256, v.Slot = d.Lock.Latest()
		v.Amendments = len(d.Lock.Amendments)
	}
	return v, nil
}

// Catalog is the versions a service reads, by ref.
type Catalog struct {
	versions map[string]*Version
}

// New is a catalog of versions.
func New(versions ...*Version) (*Catalog, error) {
	c := &Catalog{versions: map[string]*Version{}}
	for _, v := range versions {
		if _, dup := c.versions[v.Ref]; dup {
			return nil, fmt.Errorf("%s is described twice", v.Ref)
		}
		c.versions[v.Ref] = v
	}
	return c, nil
}

// Load reads documents of `registry show --json` from files and directories. A file holds one
// document, a JSON array of them, or several one after the other; a directory's *.json files are
// read in name order.
func Load(paths ...string) (*Catalog, error) {
	var versions []*Version
	for _, path := range paths {
		info, err := os.Stat(path)
		if err != nil {
			return nil, err
		}
		files := []string{path}
		if info.IsDir() {
			files, err = filepath.Glob(filepath.Join(path, "*.json"))
			if err != nil {
				return nil, err
			}
			sort.Strings(files)
		}
		for _, file := range files {
			data, err := os.ReadFile(file)
			if err != nil {
				return nil, err
			}
			docs, err := ParseDocs(data)
			if err != nil {
				return nil, fmt.Errorf("%s: %w", file, err)
			}
			for _, d := range docs {
				v, err := FromDoc(d)
				if err != nil {
					return nil, fmt.Errorf("%s: %w", file, err)
				}
				versions = append(versions, v)
			}
		}
	}
	return New(versions...)
}

// ParseDocs reads one document, an array of documents, or a stream of documents.
func ParseDocs(data []byte) ([]Doc, error) {
	trimmed := bytes.TrimSpace(data)
	if len(trimmed) == 0 {
		return nil, errors.New("empty")
	}
	if trimmed[0] == '[' {
		var docs []Doc
		if err := json.Unmarshal(trimmed, &docs); err != nil {
			return nil, err
		}
		return docs, nil
	}
	var docs []Doc
	dec := json.NewDecoder(bytes.NewReader(trimmed))
	for dec.More() {
		var d Doc
		if err := dec.Decode(&d); err != nil {
			return nil, err
		}
		docs = append(docs, d)
	}
	return docs, nil
}

// Version is the version of a ref.
func (c *Catalog) Version(ref string) (*Version, error) {
	v, ok := c.versions[ref]
	if !ok {
		return nil, fmt.Errorf("%s is not in the catalog (ship its `featctl registry show --json`)", ref)
	}
	return v, nil
}

// Refs are the catalog's refs, sorted.
func (c *Catalog) Refs() []string {
	out := make([]string, 0, len(c.versions))
	for ref := range c.versions {
		out = append(out, ref)
	}
	sort.Strings(out)
	return out
}

// Lock is registry/registry.lock.
type Lock struct {
	Versions map[string]LockEntry `json:"versions"`
}

// ReadLock reads a lock file.
func ReadLock(path string) (*Lock, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var lock Lock
	if err := json.Unmarshal(data, &lock); err != nil {
		return nil, fmt.Errorf("%s: %w", path, err)
	}
	if lock.Versions == nil {
		return nil, fmt.Errorf("%s: no versions", path)
	}
	return &lock, nil
}

// Slots is every locked version's latest slot; versions not served online are left out.
func (l *Lock) Slots() map[string]keys.Slot {
	out := map[string]keys.Slot{}
	for ref, e := range l.Versions {
		if _, slot := e.Latest(); slot != nil {
			out[ref] = slot
		}
	}
	return out
}
