package seed

import (
	"crypto/md5"
	"crypto/sha256"
	"encoding/hex"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func object(dir, bucket, key, content string) Object {
	s := sha256.Sum256([]byte(content))
	m := md5.Sum([]byte(content))
	o := Object{Bucket: bucket, Key: key, Size: int64(len(content)), ETag: hex.EncodeToString(m[:]), MD5: hex.EncodeToString(m[:]),
		SHA256: hex.EncodeToString(s[:]), ContentType: "text/plain", LastModified: "2026-01-01T00:00:00.000Z"}
	src := filepath.Join(dir, "src-"+o.SHA256)
	os.WriteFile(src, []byte(content), 0o644)
	return o
}

func TestWriteAndCheck(t *testing.T) {
	tmp := t.TempDir()
	objs := []Object{object(tmp, "b", "z", "two"), object(tmp, "b", "a", "one"), object(tmp, "a", "k", "one")}
	st := &Store{Format: Format, Epoch: "2026-01-01T00:00:00.000Z", Buckets: []BucketRec{{"a", "2026-01-01T00:00:00.000Z"}, {"b", "2026-01-01T00:00:00.000Z"}}}
	dir := filepath.Join(tmp, "seed")
	if err := Write(dir, st, objs, func(o Object) string { return filepath.Join(tmp, "src-"+o.SHA256) }); err != nil {
		t.Fatal(err)
	}
	var read []Object
	if err := ReadObjects(dir, func(o Object) error { read = append(read, o); return nil }); err != nil {
		t.Fatal(err)
	}
	if len(read) != 3 || read[0].Bucket != "a" || read[1].Key != "a" || read[2].Key != "z" {
		t.Fatalf("order: %+v", read)
	}
	files, _ := filepath.Glob(filepath.Join(dir, "data", "*", "*"))
	if len(files) != 2 {
		t.Fatalf("%d content files, identical content must be stored once", len(files))
	}
	if err := CheckContent(dir, read); err != nil {
		t.Fatal(err)
	}
	// A content file whose bytes no longer match its name fails the check.
	os.Chmod(files[0], 0o644)
	os.WriteFile(files[0], []byte("tampered"), 0o644)
	if err := CheckContent(dir, read); err == nil || !strings.Contains(err.Error(), "hashes to") {
		t.Fatalf("tampered content: %v", err)
	}
	if err := Write(dir, st, objs, nil); err == nil {
		t.Fatal("wrote into a non-empty directory")
	}
}

func TestKeysAndPatterns(t *testing.T) {
	keys, err := ParseKeys([]byte(`{"keys":[{"access_key":"builder","secret":"0123456789","grants":{"read":["ckpt*"],"create":["ckpt--*"]}}]}`))
	if err != nil || len(keys) != 1 {
		t.Fatal(err)
	}
	g := keys[0].Grants
	if !Match(g.Read, "ckpt--rh-1") || !Match(g.Create, "ckpt--rh-1") || Match(g.Create, "ckpt") || Match(g.Read, "artifacts") {
		t.Fatal("pattern matching")
	}
	for _, bad := range []string{`{"keys":[{"access_key":"x","secret":"0123456789"}]}`,
		`{"keys":[{"access_key":"abc","secret":"short"}]}`,
		`{"keys":[{"access_key":"abc","secret":"0123456789"},{"access_key":"abc","secret":"0123456789"}]}`,
		`{"keys":[],"admin":true}`} {
		if _, err := ParseKeys([]byte(bad)); err == nil {
			t.Errorf("accepted %s", bad)
		}
	}
}
