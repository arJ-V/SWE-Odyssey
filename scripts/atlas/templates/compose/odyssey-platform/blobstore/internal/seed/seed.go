// Package seed reads, writes and checks the store's read-only seed directory:
//
//	store.json      format, epoch, capacity, buckets, static keys, object count, bytes, digest
//	objects.jsonl   one object per line, sorted by bucket then key
//	data/<aa>/<sha256>  content files named by the SHA-256 of their bytes (identical content once)
//
// It also holds the key and grant types that the seed's static keys and /run/blob/keys.json share.
package seed

import (
	"bufio"
	"bytes"
	"crypto/md5"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
)

// Format names this layout in store.json.
const Format = "odyssey-blobstore-seed/1"

// Grants of one access key. Bucket patterns are an exact name or a prefix ending in '*'.
type Grants struct {
	Read    []string `json:"read,omitempty"`
	List    []string `json:"list,omitempty"`
	Write   []string `json:"write,omitempty"`
	Delete  []string `json:"delete,omitempty"`
	Create  []string `json:"create,omitempty"`  // CreateBucket (and clones) and DeleteBucket, by bucket name
	Journal bool     `json:"journal,omitempty"` // GET /_blob/journal and /_blob/digest
}

// Key is one identity.
type Key struct {
	AccessKey string `json:"access_key"`
	Secret    string `json:"secret"`
	Grants    Grants `json:"grants"`
}

// KeysFile is /run/blob/keys.json.
type KeysFile struct {
	Keys []Key `json:"keys"`
}

// BucketRec is a bucket of the seed.
type BucketRec struct {
	Name    string `json:"name"`
	Created string `json:"created"`
}

// Store is store.json.
type Store struct {
	Format        string      `json:"format"`
	Epoch         string      `json:"epoch"`
	CapacityBytes int64       `json:"capacity_bytes"`
	Buckets       []BucketRec `json:"buckets"`
	Keys          []Key       `json:"keys"`
	Objects       int         `json:"objects"`
	Bytes         int64       `json:"bytes"`
	Digest        string      `json:"digest"`
}

// Object is one line of objects.jsonl.
type Object struct {
	Bucket       string            `json:"bucket"`
	Key          string            `json:"key"`
	Size         int64             `json:"size"`
	ETag         string            `json:"etag"`
	MD5          string            `json:"md5"`
	SHA256       string            `json:"sha256"`
	ContentType  string            `json:"content_type"`
	Meta         map[string]string `json:"meta,omitempty"`
	Checksums    map[string]string `json:"checksums,omitempty"`
	LastModified string            `json:"last_modified"`
}

var (
	accessKeyRe = regexp.MustCompile(`^[A-Za-z0-9_.+=-]{3,128}$`)
	hexRe       = regexp.MustCompile(`^[0-9a-f]{64}$`)
)

// Match reports whether name matches one of patterns.
func Match(patterns []string, name string) bool {
	for _, p := range patterns {
		if prefix, ok := strings.CutSuffix(p, "*"); ok {
			if strings.HasPrefix(name, prefix) {
				return true
			}
		} else if p == name {
			return true
		}
	}
	return false
}

// ValidateKeys checks a list of keys: well-formed, non-empty secrets, unique access keys.
func ValidateKeys(keys []Key) error {
	seen := map[string]bool{}
	for _, k := range keys {
		if !accessKeyRe.MatchString(k.AccessKey) {
			return fmt.Errorf("access key %q is not 3-128 characters of [A-Za-z0-9_.+=-]", k.AccessKey)
		}
		if len(k.Secret) < 8 {
			return fmt.Errorf("access key %s: the secret must be at least 8 characters", k.AccessKey)
		}
		if seen[k.AccessKey] {
			return fmt.Errorf("access key %s appears twice", k.AccessKey)
		}
		seen[k.AccessKey] = true
	}
	return nil
}

// ParseKeys reads a keys.json document.
func ParseKeys(data []byte) ([]Key, error) {
	var f KeysFile
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&f); err != nil {
		return nil, fmt.Errorf("keys file: %w", err)
	}
	if err := ValidateKeys(f.Keys); err != nil {
		return nil, err
	}
	return f.Keys, nil
}

// DataPath is where a content file lives under a seed (or data) directory.
func DataPath(dir, sha string) string {
	return filepath.Join(dir, "data", sha[:2], sha)
}

// ReadStore reads and checks store.json.
func ReadStore(dir string) (*Store, error) {
	raw, err := os.ReadFile(filepath.Join(dir, "store.json"))
	if err != nil {
		return nil, err
	}
	var st Store
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&st); err != nil {
		return nil, fmt.Errorf("store.json: %w", err)
	}
	if st.Format != Format {
		return nil, fmt.Errorf("store.json: format %q, want %q", st.Format, Format)
	}
	if err := ValidateKeys(st.Keys); err != nil {
		return nil, fmt.Errorf("store.json: %w", err)
	}
	return &st, nil
}

// ReadObjects streams objects.jsonl, checking its order (bucket, then key) and fields.
func ReadObjects(dir string, fn func(Object) error) error {
	f, err := os.Open(filepath.Join(dir, "objects.jsonl"))
	if err != nil {
		return err
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 16<<20)
	var prevBucket, prevKey string
	line := 0
	for sc.Scan() {
		line++
		var o Object
		if err := json.Unmarshal(sc.Bytes(), &o); err != nil {
			return fmt.Errorf("objects.jsonl line %d: %w", line, err)
		}
		if line > 1 && (o.Bucket < prevBucket || (o.Bucket == prevBucket && o.Key <= prevKey)) {
			return fmt.Errorf("objects.jsonl line %d: not sorted by bucket then key", line)
		}
		if !hexRe.MatchString(o.SHA256) || o.Size < 0 || o.ETag == "" || o.Key == "" {
			return fmt.Errorf("objects.jsonl line %d: bad sha256, size, etag or key", line)
		}
		prevBucket, prevKey = o.Bucket, o.Key
		if err := fn(o); err != nil {
			return fmt.Errorf("objects.jsonl line %d: %w", line, err)
		}
	}
	return sc.Err()
}

// Write creates a seed directory dir (which must not exist or be empty). content returns the
// path of an object's bytes; each content file is copied once and checked against its SHA-256.
func Write(dir string, st *Store, objects []Object, content func(Object) string) error {
	if entries, err := os.ReadDir(dir); err == nil && len(entries) > 0 {
		return fmt.Errorf("%s is not empty", dir)
	}
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	sort.Slice(objects, func(i, j int) bool {
		if objects[i].Bucket != objects[j].Bucket {
			return objects[i].Bucket < objects[j].Bucket
		}
		return objects[i].Key < objects[j].Key
	})
	var lines bytes.Buffer
	copied := map[string]bool{}
	for _, o := range objects {
		if !copied[o.SHA256] {
			if err := copyChecked(content(o), DataPath(dir, o.SHA256), o.SHA256); err != nil {
				return err
			}
			copied[o.SHA256] = true
		}
		b, err := json.Marshal(o)
		if err != nil {
			return err
		}
		lines.Write(b)
		lines.WriteByte('\n')
	}
	if err := os.WriteFile(filepath.Join(dir, "objects.jsonl"), lines.Bytes(), 0o644); err != nil {
		return err
	}
	raw, err := json.MarshalIndent(st, "", " ")
	if err != nil {
		return err
	}
	return os.WriteFile(filepath.Join(dir, "store.json"), append(raw, '\n'), 0o644)
}

func copyChecked(src, dst, sha string) error {
	in, err := os.Open(src)
	if err != nil {
		return err
	}
	defer in.Close()
	if err := os.MkdirAll(filepath.Dir(dst), 0o755); err != nil {
		return err
	}
	out, err := os.OpenFile(dst, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o644)
	if err != nil {
		return err
	}
	h := sha256.New()
	if _, err := io.Copy(io.MultiWriter(out, h), in); err != nil {
		out.Close()
		return err
	}
	if err := out.Close(); err != nil {
		return err
	}
	if got := hex.EncodeToString(h.Sum(nil)); got != sha {
		return fmt.Errorf("%s: content hashes to %s, not %s", src, got, sha)
	}
	return nil
}

// CheckContent hashes every file under dir/data (each must be named by its SHA-256, in the
// directory of its first two hex digits) and checks that every object names a present file of
// its size and MD5, with a well-formed ETag.
func CheckContent(dir string, objects []Object) error {
	type facts struct {
		size int64
		md5  string
	}
	files := map[string]facts{}
	root := filepath.Join(dir, "data")
	err := filepath.WalkDir(root, func(path string, d os.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return err
		}
		name := d.Name()
		if !d.Type().IsRegular() || !hexRe.MatchString(name) || filepath.Base(filepath.Dir(path)) != name[:2] ||
			filepath.Dir(filepath.Dir(path)) != root {
			return fmt.Errorf("%s: not a content file (data/<aa>/<sha256>)", path)
		}
		f, err := os.Open(path)
		if err != nil {
			return err
		}
		defer f.Close()
		hs, hm := sha256.New(), md5.New()
		n, err := io.Copy(io.MultiWriter(hs, hm), f)
		if err != nil {
			return err
		}
		if got := hex.EncodeToString(hs.Sum(nil)); got != name {
			return fmt.Errorf("%s: content hashes to %s (the name must be its SHA-256)", path, got)
		}
		files[name] = facts{n, hex.EncodeToString(hm.Sum(nil))}
		return nil
	})
	if err != nil && !os.IsNotExist(err) {
		return err
	}
	for _, o := range objects {
		f, ok := files[o.SHA256]
		if !ok {
			return fmt.Errorf("%s/%s: content file data/%s/%s is missing", o.Bucket, o.Key, o.SHA256[:2], o.SHA256)
		}
		if f.size != o.Size || f.md5 != o.MD5 {
			return fmt.Errorf("%s/%s: size %d md5 %s, but its content file has %d bytes, md5 %s",
				o.Bucket, o.Key, o.Size, o.MD5, f.size, f.md5)
		}
		if i := strings.LastIndex(o.ETag, "-"); i >= 0 {
			if n, err := strconv.Atoi(o.ETag[i+1:]); err != nil || n < 1 || n > 10000 || len(o.ETag[:i]) != 32 {
				return fmt.Errorf("%s/%s: bad multipart ETag %q", o.Bucket, o.Key, o.ETag)
			}
		} else if o.ETag != o.MD5 {
			return fmt.Errorf("%s/%s: a single-part ETag must be the content's MD5", o.Bucket, o.Key)
		}
	}
	return nil
}
