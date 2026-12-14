// Package index is the store's only mutable structure: bucket -> sorted keys -> entry. Entries
// are immutable (a write replaces one), so a clone shares them with its base.
package index

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"sort"
	"strconv"
	"strings"
	"time"
)

// TimeFormat is how times appear in seeds, listings and the digest (UTC, milliseconds).
const TimeFormat = "2006-01-02T15:04:05.000Z"

// FormatTime renders t in TimeFormat.
func FormatTime(t time.Time) string { return t.UTC().Format(TimeFormat) }

// ParseTime reads TimeFormat (or any RFC 3339 time).
func ParseTime(s string) (time.Time, error) {
	t, err := time.Parse(time.RFC3339Nano, s)
	if err != nil {
		return time.Time{}, err
	}
	return t.UTC().Truncate(time.Millisecond), nil
}

// Entry is one object version: metadata and where its bytes are.
type Entry struct {
	Size         int64
	ETag         string // unquoted
	MD5          string // hex MD5 of the whole content (the ETag of a copy)
	SHA256       string // hex; also the content file's name
	ContentType  string
	Meta         map[string]string // user metadata, lower-case names without x-amz-meta-
	Checksums    map[string]string // algorithm -> wire value ("...-N" for a composite)
	LastModified time.Time
	Live         bool // the content file is on the writable layer (reference counted), not the seed
}

// Bucket holds its keys in ascending byte order.
type Bucket struct {
	Name    string
	Created time.Time
	CloneOf string
	keys    []string
	m       map[string]*Entry
	bytes   int64
}

// NewBucket is an empty bucket.
func NewBucket(name string, created time.Time, cloneOf string) *Bucket {
	return &Bucket{Name: name, Created: created, CloneOf: cloneOf, m: map[string]*Entry{}}
}

func (b *Bucket) Len() int       { return len(b.keys) }
func (b *Bucket) Bytes() int64   { return b.bytes }
func (b *Bucket) Keys() []string { return b.keys }

// Get returns the entry of key, or nil.
func (b *Bucket) Get(key string) *Entry { return b.m[key] }

// Put sets key to e and returns the entry it replaced, if any.
func (b *Bucket) Put(key string, e *Entry) *Entry {
	old := b.m[key]
	if old == nil {
		i := sort.SearchStrings(b.keys, key)
		b.keys = append(b.keys, "")
		copy(b.keys[i+1:], b.keys[i:])
		b.keys[i] = key
	} else {
		b.bytes -= old.Size
	}
	b.m[key] = e
	b.bytes += e.Size
	return old
}

// AppendSorted adds a key greater than every key present (seed loading).
func (b *Bucket) AppendSorted(key string, e *Entry) error {
	if n := len(b.keys); n > 0 && b.keys[n-1] >= key {
		return fmt.Errorf("bucket %s: key %q is not after %q", b.Name, key, b.keys[n-1])
	}
	b.keys = append(b.keys, key)
	b.m[key] = e
	b.bytes += e.Size
	return nil
}

// Delete removes key and returns its entry, or nil.
func (b *Bucket) Delete(key string) *Entry {
	old := b.m[key]
	if old == nil {
		return nil
	}
	i := sort.SearchStrings(b.keys, key)
	b.keys = append(b.keys[:i], b.keys[i+1:]...)
	delete(b.m, key)
	b.bytes -= old.Size
	return old
}

// Copy is an independent bucket holding the same entries (no bytes are copied).
func (b *Bucket) Copy(name string, created time.Time, cloneOf string) *Bucket {
	c := &Bucket{Name: name, Created: created, CloneOf: cloneOf, bytes: b.bytes,
		keys: append([]string(nil), b.keys...), m: make(map[string]*Entry, len(b.m))}
	for k, e := range b.m {
		c.m[k] = e
	}
	return c
}

// Digest is the SHA-256 of the canonical state of buckets: every bucket (name, creation time,
// clone base) and, in key order, every object's key, ETag, size, SHA-256, content type, user
// metadata and LastModified.
func Digest(buckets []*Bucket) string {
	sorted := append([]*Bucket(nil), buckets...)
	sort.Slice(sorted, func(i, j int) bool { return sorted[i].Name < sorted[j].Name })
	h := sha256.New()
	for _, b := range sorted {
		fmt.Fprintf(h, "B %s %s %s\n", strconv.Quote(b.Name), FormatTime(b.Created), strconv.Quote(b.CloneOf))
		for _, k := range b.keys {
			e := b.m[k]
			meta := []byte("{}")
			if len(e.Meta) > 0 {
				meta, _ = json.Marshal(e.Meta)
			}
			fmt.Fprintf(h, "O %s %s %d %s %s %s %s\n", strconv.Quote(k), e.ETag, e.Size, e.SHA256,
				strconv.Quote(e.ContentType), meta, FormatTime(e.LastModified))
		}
	}
	return hex.EncodeToString(h.Sum(nil))
}

// ListParams are ListObjectsV2's inputs (Token decoded).
type ListParams struct {
	Prefix, Delimiter, StartAfter, Token string
	MaxKeys                              int
}

// Item is one listed object.
type Item struct {
	Key   string
	Entry *Entry
}

// ListResult is one page.
type ListResult struct {
	Contents       []Item
	CommonPrefixes []string
	Truncated      bool
	Last           string // the last key or common prefix returned (the next token's content)
}

// List returns one page of keys in ascending byte order, rolling keys up to common prefixes at
// the delimiter. A page resumes strictly after Token (a key, or a common prefix whose keys are
// then all skipped) and after StartAfter.
func (b *Bucket) List(p ListParams) ListResult {
	var res ListResult
	if p.MaxKeys <= 0 {
		return res
	}
	after := p.StartAfter
	skipPrefix := ""
	if p.Token != "" {
		if p.Token > after {
			after = p.Token
		}
		if p.Delimiter != "" && strings.HasPrefix(p.Token, p.Prefix) &&
			strings.Contains(p.Token[len(p.Prefix):], p.Delimiter) {
			skipPrefix = p.Token
		}
	}
	keys := b.keys
	i := sort.Search(len(keys), func(j int) bool { return keys[j] > after && keys[j] >= p.Prefix })
	if skipPrefix != "" {
		i = skipPast(keys, i, skipPrefix)
	}
	count := 0
	for i < len(keys) {
		k := keys[i]
		if !strings.HasPrefix(k, p.Prefix) {
			break
		}
		if p.Delimiter != "" {
			rest := k[len(p.Prefix):]
			if j := strings.Index(rest, p.Delimiter); j >= 0 {
				cp := p.Prefix + rest[:j+len(p.Delimiter)]
				if count == p.MaxKeys {
					res.Truncated = true
					break
				}
				res.CommonPrefixes = append(res.CommonPrefixes, cp)
				res.Last = cp
				count++
				i = skipPast(keys, i, cp)
				continue
			}
		}
		if count == p.MaxKeys {
			res.Truncated = true
			break
		}
		res.Contents = append(res.Contents, Item{k, b.m[k]})
		res.Last = k
		count++
		i++
	}
	return res
}

// skipPast returns the first index at or after i whose key does not start with prefix.
func skipPast(keys []string, i int, prefix string) int {
	return i + sort.Search(len(keys)-i, func(j int) bool {
		k := keys[i+j]
		return k > prefix && !strings.HasPrefix(k, prefix)
	})
}
